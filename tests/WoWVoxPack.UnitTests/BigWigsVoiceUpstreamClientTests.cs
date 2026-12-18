using System.Diagnostics;
using System.Formats.Tar;
using System.IO.Compression;
using System.Net;
using System.Text;

using WoWVoxPack.AddOns.BigWigs_Voice;
using WoWVoxPack.TTS;

namespace WoWVoxPack.UnitTests;

public class BigWigsVoiceUpstreamClientTests
{
    private const string ArchiveUrl = "https://github.com/BigWigsMods/BigWigs_Voice/archive/HEAD.tar.gz";
    private const string Top = "BigWigs_Voice-abc123";

    [Fact]
    public async Task GetSoundFilesAsync_ReadsToolsSpellListsFromOneArchive()
    {
        byte[] archive = TarGz(
            FileEntry($"{Top}/Tools/spells_other.txt", "222\tWing Buffet=bʌf.ɪt\n"),
            FileEntry($"{Top}/Tools/spells.txt", "; Boss\n111\tShadow Bolt\n"),
            FileEntry($"{Top}/Tools/generate.txt", "333\tGenerate\n"),
            FileEntry($"{Top}/Tools/spells.lua", "444\tLua\n"),
            FileEntry($"{Top}/Tools/old/spells.txt", "555\tNested\n"),
            FileEntry($"{Top}/spells.txt", "666\tTop Level\n"),
            FileEntry($"{Top}/Docs/spells.txt", "777\tWrong Folder\n"),
            FileEntry($"{Top}/tools/spells_x.txt", "801\tLower Case Folder\n"),
            FileEntry($"{Top}/Tools/Spells_x.txt", "802\tUpper Case Prefix\n"),
            FileEntry($"{Top}/Tools/spells_x.TXT", "803\tUpper Case Extension\n"),
            FileEntry($"{Top}/extra/Tools/spells_x.txt", "804\tDeeper Tools\n"),
            FileEntry($"{Top}/Sounds/111.ogg", "audio"));
        FakeHandler handler = new(HttpStatusCode.OK, archive);
        BigWigsVoiceUpstreamClient client = new(new HttpClient(handler));

        BigWigsVoiceSoundFile[] soundFiles = (await client.GetSoundFilesAsync()).ToArray();

        Assert.Equal(
            [("111", "Shadow Bolt"), ("222", "Wing Buffet")],
            soundFiles.Select(sound => (sound.SpellId, sound.Text)));
        PronunciationHint hint = Assert.Single(soundFiles[1].ImportedPronunciations!);
        Assert.Equal(new Pronunciation("Buffet", "bʌf.ɪt"), hint.Pronunciation);
        Assert.Equal("upstream:spells_other.txt:1", hint.Origin);
        HttpRequestMessage request = Assert.Single(handler.Requests);
        Assert.Equal(HttpMethod.Get, request.Method);
        Assert.Equal(new Uri(ArchiveUrl), request.RequestUri);
    }

    [Fact]
    public async Task GetSoundFilesAsync_KeepsDuplicateIdsInFileThenLineOrder()
    {
        byte[] archive = TarGz(
            FileEntry($"{Top}/Tools/spells-b.txt", "111\tFrom B\n"),
            FileEntry($"{Top}/Tools/spells-a.txt", "111\tFrom A First\n111\tFrom A Second\n"));
        BigWigsVoiceUpstreamClient client = new(new HttpClient(new FakeHandler(HttpStatusCode.OK, archive)));

        BigWigsVoiceSoundFile[] soundFiles = (await client.GetSoundFilesAsync()).ToArray();

        Assert.Equal(["From A First", "From A Second", "From B"], soundFiles.Select(sound => sound.Text));
        Assert.All(soundFiles, sound => Assert.Equal("111", sound.SpellId));
    }

    [Fact]
    public async Task GetSoundFilesAsync_Throws_WhenArchiveHasNoSpellLists()
    {
        byte[] archive = TarGz(FileEntry($"{Top}/Tools/generate.txt", "333\tGenerate\n"));
        BigWigsVoiceUpstreamClient client = new(new HttpClient(new FakeHandler(HttpStatusCode.OK, archive)));

        await Assert.ThrowsAsync<InvalidOperationException>(() => client.GetSoundFilesAsync());
    }

    [Fact]
    public async Task GetSoundFilesAsync_Throws_WhenASpellListIsALink()
    {
        byte[] archive = TarGz(
            FileEntry($"{Top}/Tools/spells.txt", "111\tShadow Bolt\n"),
            new PaxTarEntry(TarEntryType.SymbolicLink, $"{Top}/Tools/spells_link.txt") { LinkName = "spells.txt" },
            FileEntry($"{Top}/Tools/spells_other.txt", "222\tFrost Nova\n"));
        BigWigsVoiceUpstreamClient client = new(new HttpClient(new FakeHandler(HttpStatusCode.OK, archive)));

        InvalidOperationException exception =
            await Assert.ThrowsAsync<InvalidOperationException>(() => client.GetSoundFilesAsync());

        Assert.Contains("Tools/spells_link.txt", exception.Message);
    }

    [Fact]
    public async Task GetSoundFilesAsync_ReadsAnEmptySpellListAsNoSpells()
    {
        byte[] archive = TarGz(
            FileEntry($"{Top}/Tools/spells.txt", "111\tShadow Bolt\n"),
            FileEntry($"{Top}/Tools/spells_empty.txt", string.Empty));
        BigWigsVoiceUpstreamClient client = new(new HttpClient(new FakeHandler(HttpStatusCode.OK, archive)));

        IEnumerable<BigWigsVoiceSoundFile> soundFiles = await client.GetSoundFilesAsync();

        Assert.Single(soundFiles);
    }

    [Fact]
    public async Task GetSoundFilesAsync_Throws_WhenArchiveIsTruncated()
    {
        byte[] archive = ShortThenLongSpellLists();
        byte[] truncated = archive[..(archive.Length / 2)];
        BigWigsVoiceUpstreamClient client = new(new HttpClient(new FakeHandler(HttpStatusCode.OK, truncated)));

        await Assert.ThrowsAsync<EndOfStreamException>(() => client.GetSoundFilesAsync());
    }

    [Fact]
    public async Task GetSoundFilesAsync_Throws_WhenDownloadFails()
    {
        BigWigsVoiceUpstreamClient client = new(new HttpClient(new FakeHandler(HttpStatusCode.NotFound, [])));

        await Assert.ThrowsAsync<HttpRequestException>(() => client.GetSoundFilesAsync());
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task GetSoundFilesAsync_TimesOut_WhenTheBodyStalls(bool insideASpellList)
    {
        // A small archive stalls between entries; half of a long list stalls inside its text.
        byte[] archive = insideASpellList
            ? ShortThenLongSpellLists()
            : TarGz(FileEntry($"{Top}/Tools/spells.txt", "111\tShadow Bolt\n"));
        StallingHandler handler = new(archive[..(archive.Length / 2)]);
        BigWigsVoiceUpstreamClient client = new(new HttpClient(handler))
        {
            DownloadLimit = TimeSpan.FromMilliseconds(200)
        };

        Stopwatch elapsed = Stopwatch.StartNew();
        TimeoutException exception = await Assert.ThrowsAsync<TimeoutException>(() => client.GetSoundFilesAsync());

        Assert.Contains(ArchiveUrl, exception.Message);
        Assert.True(elapsed.Elapsed < StallingHandler.Stall / 2, $"took {elapsed.Elapsed}");
    }

    [Fact]
    public async Task GetSoundFilesAsync_SurfacesCallerCancellation()
    {
        StallingHandler handler = new(prefix: null);
        BigWigsVoiceUpstreamClient client = new(new HttpClient(handler))
        {
            DownloadLimit = TimeSpan.FromMinutes(1)
        };
        using CancellationTokenSource caller = new(TimeSpan.FromMilliseconds(100));

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => client.GetSoundFilesAsync(caller.Token));
        Assert.True(handler.RequestCancelled);
    }

    private static byte[] ShortThenLongSpellLists()
    {
        StringBuilder longList = new();
        for (int i = 0; i < 2000; i++)
        {
            longList.Append(1000 + i).Append("\tSpell ").Append((i * 7919) % 100003).Append('\n');
        }

        return TarGz(
            FileEntry($"{Top}/Tools/spells-a.txt", "111\tShadow Bolt\n"),
            FileEntry($"{Top}/Tools/spells-b.txt", longList.ToString()));
    }

    private static PaxTarEntry FileEntry(string name, string content) =>
        new(TarEntryType.RegularFile, name) { DataStream = new MemoryStream(Encoding.UTF8.GetBytes(content)) };

    private static byte[] TarGz(params TarEntry[] entries)
    {
        using MemoryStream output = new();
        using (GZipStream gzip = new(output, CompressionLevel.Fastest, leaveOpen: true))
        using (TarWriter tar = new(gzip, TarEntryFormat.Pax))
        {
            tar.WriteEntry(new PaxGlobalExtendedAttributesTarEntry(
                new Dictionary<string, string> { ["comment"] = "abc123" }));
            tar.WriteEntry(new PaxTarEntry(TarEntryType.Directory, $"{Top}/"));
            tar.WriteEntry(new PaxTarEntry(TarEntryType.Directory, $"{Top}/Tools/"));
            foreach (TarEntry entry in entries)
            {
                tar.WriteEntry(entry);
            }
        }

        return output.ToArray();
    }

    private sealed class FakeHandler(HttpStatusCode status, byte[] body) : HttpMessageHandler
    {
        public List<HttpRequestMessage> Requests { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Requests.Add(request);
            return Task.FromResult(new HttpResponseMessage(status) { Content = new ByteArrayContent(body) });
        }
    }

    /// <summary>
    /// Sends <paramref name="prefix"/> and then stalls; with no prefix the headers stall. A stall
    /// nobody cancels ends after <see cref="Stall"/> as a 503 or a truncated body, so a lost token
    /// fails the test instead of hanging it.
    /// </summary>
    private sealed class StallingHandler(byte[]? prefix) : HttpMessageHandler
    {
        public static TimeSpan Stall { get; } = TimeSpan.FromSeconds(10);

        public bool RequestCancelled { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request, CancellationToken cancellationToken)
        {
            if (prefix is null)
            {
                try
                {
                    await Task.Delay(Stall, cancellationToken);
                }
                catch (OperationCanceledException)
                {
                    RequestCancelled = true;
                    throw;
                }

                return new HttpResponseMessage(HttpStatusCode.ServiceUnavailable);
            }

            return new HttpResponseMessage(HttpStatusCode.OK) { Content = new StreamContent(new StallingStream(prefix!)) };
        }
    }

    private sealed class StallingStream(byte[] prefix) : Stream
    {
        private int _position;

        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => throw new NotSupportedException();

        public override long Position
        {
            get => throw new NotSupportedException();
            set => throw new NotSupportedException();
        }

        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            if (_position < prefix.Length)
            {
                int count = Math.Min(buffer.Length, prefix.Length - _position);
                prefix.AsMemory(_position, count).CopyTo(buffer);
                _position += count;
                return count;
            }

            await Task.Delay(StallingHandler.Stall, cancellationToken);
            return 0;
        }

        public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken) =>
            ReadAsync(buffer.AsMemory(offset, count), cancellationToken).AsTask();

        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();

        public override void Flush()
        {
        }

        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();

        public override void SetLength(long value) => throw new NotSupportedException();

        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }
}
