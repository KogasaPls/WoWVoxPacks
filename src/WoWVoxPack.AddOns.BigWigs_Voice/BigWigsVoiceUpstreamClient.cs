using System.Formats.Tar;
using System.IO.Compression;

namespace WoWVoxPack.AddOns.BigWigs_Voice;

public sealed class BigWigsVoiceUpstreamClient(
    HttpClient httpClient)
    : IBigWigsVoiceUpstreamClient
{
    // HEAD is upstream's default branch; the archive needs no API call.
    private const string ArchiveUrl = "https://github.com/BigWigsMods/BigWigs_Voice/archive/HEAD.tar.gz";

    // HttpClient.Timeout stops at the response headers; this bounds the whole body (about 33 MB).
    private static readonly TimeSpan DefaultDownloadLimit = TimeSpan.FromMinutes(5);

    internal TimeSpan DownloadLimit { get; init; } = DefaultDownloadLimit;

    private HttpClient HttpClient { get; } = httpClient;

    public async Task<IEnumerable<BigWigsVoiceSoundFile>> GetSoundFilesAsync(
        CancellationToken cancellationToken = default)
    {
        List<SpellListFile> spellListFiles = await GetSpellListFilesAsync(cancellationToken);

        // The pack follows upstream's default branch on purpose, so a rename or a move there is
        // expected to reach us. Reaching us as an empty spell list is not: it builds a pack with
        // nothing in it and reads as an upstream that dropped every spell.
        if (spellListFiles.Count == 0)
        {
            throw new InvalidOperationException(
                "BigWigs_Voice/Tools has no spells*.txt. The upstream layout has changed.");
        }

        return spellListFiles
            .OrderBy(spellListFile => spellListFile.FileName, StringComparer.Ordinal)
            .SelectMany(spellListFile => spellListFile.SoundFiles)
            .ToArray();
    }

    private async Task<List<SpellListFile>> GetSpellListFilesAsync(CancellationToken cancellationToken)
    {
        using CancellationTokenSource download = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        download.CancelAfter(DownloadLimit);
        try
        {
            return await ReadArchiveAsync(download.Token);
        }
        catch (OperationCanceledException) when (download.IsCancellationRequested
                                                 && !cancellationToken.IsCancellationRequested)
        {
            throw new TimeoutException($"Downloading {ArchiveUrl} took longer than {DownloadLimit}.");
        }
    }

    private async Task<List<SpellListFile>> ReadArchiveAsync(CancellationToken cancellationToken)
    {
        using HttpResponseMessage response =
            await HttpClient.GetAsync(ArchiveUrl, HttpCompletionOption.ResponseHeadersRead, cancellationToken);
        response.EnsureSuccessStatusCode();

        await using Stream body = await response.Content.ReadAsStreamAsync(cancellationToken);
        await using GZipStream gzip = new(body, CompressionMode.Decompress);
        await using TarReader tar = new(gzip);

        List<SpellListFile> spellListFiles = [];
        while (await tar.GetNextEntryAsync(cancellationToken: cancellationToken) is { } entry)
        {
            // Entries sit under one top-level directory named after the commit.
            if (entry.Name.Split('/') is not [_, "Tools", var fileName]
                || !fileName.StartsWith("spells", StringComparison.Ordinal)
                || !fileName.EndsWith(".txt", StringComparison.Ordinal))
            {
                continue;
            }

            if (entry.EntryType is not (TarEntryType.RegularFile or TarEntryType.V7RegularFile))
            {
                throw new InvalidOperationException(
                    $"BigWigs_Voice archive entry {entry.Name} is a {entry.EntryType}, not a file.");
            }

            // An empty file has no data stream.
            using StreamReader reader = new(entry.DataStream ?? Stream.Null);
            spellListFiles.Add(new SpellListFile(fileName, await reader.ReadToEndAsync(cancellationToken)));
        }

        return spellListFiles;
    }
}
