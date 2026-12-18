using System.Text.Json;

namespace WoWVoxPack.TTS;

public sealed class SoundFileManifest
{
    private readonly IReadOnlyDictionary<string, SoundFile> _recordingsByFileName;

    private SoundFileManifest(IReadOnlyDictionary<string, SoundFile> recordingsByFileName)
    {
        _recordingsByFileName = recordingsByFileName;
    }

    public static async Task<SoundFileManifest> LoadAsync(string path, CancellationToken cancellationToken = default)
    {
        if (!File.Exists(path))
        {
            return new SoundFileManifest(new Dictionary<string, SoundFile>(StringComparer.OrdinalIgnoreCase));
        }

        string json = await File.ReadAllTextAsync(path, cancellationToken);
        List<SoundFile> soundFiles =
            JsonSerializer.Deserialize<List<SoundFile>>(json, SoundFileJsonContext.Default.ListSoundFile) ??
            throw new Exception("Failed to deserialize sound files.");

        // By file name, not by key: the file is what was rendered, and several registrations may
        // point at one. AddOnBuilder rejects a build whose entries disagree about a file, so any
        // of them describes it.
        return new SoundFileManifest(
            soundFiles
                .GroupBy(f => f.FileName, StringComparer.OrdinalIgnoreCase)
                .ToDictionary(g => g.Key, g => g.First(), StringComparer.OrdinalIgnoreCase));
    }

    /// <summary>The entries whose recording this build has to render.</summary>
    /// <remarks>Voice, rate, pitch and sample rate are not part of the per-entry comparison.</remarks>
    public IEnumerable<SoundFile> FilesToCreate(IEnumerable<SoundFile> currentSoundFiles, string soundDirectory,
        bool recipeChanged = false, bool allowFullRerender = false)
    {
        List<SoundFile> current = currentSoundFiles.ToList();

        if (recipeChanged)
        {
            return current.DistinctBy(f => f.FileName, StringComparer.OrdinalIgnoreCase);
        }

        IEnumerable<SoundFile> missing =
            current.Where(f => !File.Exists(Path.Combine(soundDirectory, f.FileName)));
        IEnumerable<SoundFile> changed = current.Where(f => !IsSameContentAsManifestEntry(f));

        SoundFile[] toCreate = WithDependentCompositions(current, missing.UnionBy(changed, f => f.FileName));
        GuardAgainstUnintendedFullRerender(toCreate.Length, allowFullRerender);

        return toCreate;
    }

    /// <summary>
    /// Files this build no longer names but the last one did. An upstream that drops a spell
    /// leaves its recording behind otherwise, and it keeps shipping in every archive: 365 per
    /// BigWigs voice had accumulated by the 12.1.0 sync. Only files the previous manifest knew
    /// about are returned, so anything placed in the folder by hand is left alone.
    /// </summary>
    public IEnumerable<string> FilesToRemove(IEnumerable<SoundFile> currentSoundFiles)
    {
        HashSet<string> keep = new(currentSoundFiles.Select(f => f.FileName), StringComparer.OrdinalIgnoreCase);

        string[] removals = _recordingsByFileName.Keys
            .Where(fileName => !keep.Contains(fileName))
            .ToArray();

        if (removals.Length > RemovalLimit())
        {
            throw new InvalidOperationException(
                $"The build registers {keep.Count} recordings where the last one had " +
                $"{_recordingsByFileName.Count}, which would delete {removals.Length}. That is a " +
                "vocabulary that failed to load, not a pack that shrank.");
        }

        return removals;
    }

    /// <summary>
    /// The entries for a pack whose build stopped partway: what the finished files now say, and
    /// the previous entry for everything else. Keeping every previous entry means a file this
    /// build would have retired is still found and removed by the retry.
    /// </summary>
    public IEnumerable<SoundFile> AfterPartialRender(IEnumerable<SoundFile> currentSoundFiles,
        IEnumerable<string> renderedFileNames)
    {
        HashSet<string> rendered = new(renderedFileNames, StringComparer.OrdinalIgnoreCase);

        return currentSoundFiles.Where(f => rendered.Contains(f.FileName))
            .Concat(_recordingsByFileName.Values.Where(f => !rendered.Contains(f.FileName)));
    }

    public Task SaveAsync(string path, IEnumerable<SoundFile> soundFiles, CancellationToken cancellationToken = default)
    {
        string json = JsonSerializer.Serialize(soundFiles.OrderBy(s => s.FileName).ToList(),
            SoundFileJsonContext.Default.ListSoundFile);
        return AtomicFile.WriteAllTextAsync(path, json, cancellationToken);
    }

    /// <summary>A composed recording is rebuilt whenever one of its sources is, or it keeps the old take.</summary>
    private static SoundFile[] WithDependentCompositions(IEnumerable<SoundFile> current, IEnumerable<SoundFile> toCreate)
    {
        SoundFile[] rendering = toCreate.ToArray();
        HashSet<string> renderingFileNames = new(rendering.Select(f => f.FileName), StringComparer.OrdinalIgnoreCase);
        IEnumerable<SoundFile> dependents = current.Where(f =>
            f.Composition?.Parts.Any(part => renderingFileNames.Contains(part.FileName)) == true);

        return rendering.UnionBy(dependents, f => f.FileName, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    /// <summary>
    /// Refuses to spend on a re-render nobody asked for. Changing the shape of a field the
    /// manifest compares, as moving spell names from SSML to text did, silently marks every entry
    /// in the pack as changed: that run billed 5,167 calls before it was noticed, and would have
    /// billed 30,000. A recipe change is the one case where re-rendering everything is the point,
    /// and it arrives here as <paramref name="allowFullRerender"/>.
    /// </summary>
    private void GuardAgainstUnintendedFullRerender(int count, bool allowFullRerender)
    {
        if (allowFullRerender || _recordingsByFileName.Count == 0 || count <= RerenderLimit())
        {
            return;
        }

        throw new InvalidOperationException(
            $"The build would render {count} of {_recordingsByFileName.Count} recordings, past the " +
            $"{RerenderLimit()} a routine build is allowed. Run with --Matrix:DryRun true to see what " +
            "changed, and --Matrix:AllowFullRerender true if rendering all of them is the intent.");
    }

    /// <summary>
    /// How much of a pack one build may re-render without saying so. Generous enough for a season
    /// of upstream additions, which arrive as new files rather than changed ones and are exempt
    /// anyway, and far below the whole-pack churn a comparison bug produces.
    /// </summary>
    private int RerenderLimit()
    {
        const int alwaysAllowed = 200;

        return Math.Max(alwaysAllowed, (_recordingsByFileName.Count + 3) / 4);
    }

    /// <summary>
    /// How much of a pack may disappear in one build. The spell list comes from an archive of
    /// upstream's default branch, and a renamed or moved file there yields fewer entries and no
    /// error, which would otherwise delete a whole voice pack and commit it. Half, because that is
    /// the same line the update workflow draws on a vocabulary that suddenly shrank, and a builder
    /// that refuses earlier than the workflow does would fail the sync it is supposed to be
    /// protecting. Small packs get a flat allowance so that retiring a handful of callouts still
    /// works.
    /// </summary>
    /// <remarks>
    /// Rounded up, because the workflow refuses a vocabulary that fell <em>below</em> half and so
    /// accepts exactly half. An odd count is where that differs: NSRT's 67 recordings may come
    /// back as 33, which is 34 removals, and a limit of 33 would fail the build the workflow just
    /// waved through.
    /// </remarks>
    private int RemovalLimit()
    {
        const int alwaysAllowed = 10;

        return Math.Max(alwaysAllowed, (_recordingsByFileName.Count + 1) / 2);
    }

    /// <summary>
    /// A file the manifest has never seen counts as unchanged: with it already on disk there is
    /// nothing to render, and a re-key of an addon therefore costs nothing. Only the speech is
    /// compared, because only the speech is in the recording. Comparing display names instead
    /// would re-render adds.ogg on every build, since five ExBoss labels answer to it.
    /// </summary>
    private bool IsSameContentAsManifestEntry(SoundFile soundFile)
    {
        if (!_recordingsByFileName.TryGetValue(soundFile.FileName, out SoundFile? existing))
        {
            return true;
        }

        return SoundFileContentEqualityComparer.Default.Equals(soundFile, existing);
    }
}
