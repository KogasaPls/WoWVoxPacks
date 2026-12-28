namespace WoWVoxPack.AddOns.BigWigs_Voice;

/// <summary>
/// Spells BigWigs announces that BigWigs_Voice lacks or still has an old name for, kept in its
/// Tools/spells-*.txt format. An entry replaces an upstream one only under a different name, so a
/// spell upstream caught up on keeps upstream's pronunciation.
/// </summary>
public sealed class BigWigsVoicePendingSpells
{
    public const string FileName = "bigwigs-voice-pending-spells.txt";

    private BigWigsVoicePendingSpells(IReadOnlyList<BigWigsVoiceSoundFile> soundFiles)
    {
        SoundFiles = soundFiles;
    }

    public static BigWigsVoicePendingSpells Empty { get; } = new([]);

    public IReadOnlyList<BigWigsVoiceSoundFile> SoundFiles { get; }

    public static BigWigsVoicePendingSpells Load(string path)
    {
        return Parse(Path.GetFileName(path), File.ReadAllText(path));
    }

    public static BigWigsVoicePendingSpells Parse(string fileName, string content)
    {
        return new BigWigsVoicePendingSpells(new SpellListFile(fileName, content, "pending").SoundFiles.ToArray());
    }

    /// <summary>The pending entries upstream now lists under the same name, which the file should drop.</summary>
    public IReadOnlyList<BigWigsVoiceSoundFile> ListedUpstream(IEnumerable<BigWigsVoiceSoundFile> upstream)
    {
        ILookup<string, string?> upstreamNames = upstream.ToLookup(sound => sound.SpellId, sound => sound.Text,
            StringComparer.OrdinalIgnoreCase);

        return SoundFiles
            .Where(sound => upstreamNames[sound.SpellId].Contains(sound.Text, StringComparer.OrdinalIgnoreCase))
            .ToArray();
    }
}
