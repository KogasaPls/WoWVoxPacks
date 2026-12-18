using WoWVoxPack.AddOns.BigWigs_Voice;
using WoWVoxPack.TTS;

namespace WoWVoxPack.UnitTests;

public class SpellListFileTests
{
    [Fact]
    public void SoundFiles_ParsesTabSeparatedIdAndName()
    {
        SpellListFile file = new("spells.txt", "111\tShadow Bolt\n222\tFrost Nova\n");

        BigWigsVoiceSoundFile[] soundFiles = file.SoundFiles.ToArray();

        Assert.Equal(["111", "222"], soundFiles.Select(sound => sound.SpellId));
        Assert.Equal(["Shadow Bolt", "Frost Nova"], soundFiles.Select(sound => sound.Text));
        Assert.Equal("111.ogg", soundFiles[0].FileName);
    }

    [Fact]
    public void SoundFiles_SkipsCommentsBlankLinesAndMalformedLines()
    {
        SpellListFile file = new("spells.txt",
            "; Boss: Kith'ix\n;999\tCommented Out\n\n   \n111\tShadow Bolt\nno tab here\n222\tToo\tMany\n333\tVoidswarm\n");

        Assert.Equal(["111", "333"], file.SoundFiles.Select(sound => sound.SpellId));
    }

    [Theory]
    [InlineData("\r\n")]
    [InlineData("\r")]
    public void SoundFiles_ParseTheSameWithAnyLineEnding(string newLine)
    {
        const string lf = "; Boss\n111\tShadow Bolt\n222\tFrost Nova\n";
        SpellListFile expected = new("spells.txt", lf);
        SpellListFile actual = new("spells.txt", lf.Replace("\n", newLine));

        Assert.Equal(
            expected.SoundFiles.Select(sound => (sound.SpellId, sound.Text)),
            actual.SoundFiles.Select(sound => (sound.SpellId, sound.Text)));
        Assert.Equal(2, actual.SoundFiles.Count());
    }

    [Fact]
    public void SoundFiles_RecordSourceFileAndLineNumberAsOrigin()
    {
        SpellListFile upstream = new("spells-mid-raid.txt", "; Boss\n\n111\tWing Buffet=bʌf.ɪt\n");
        SpellListFile pending = new("pending.txt", "222\tWing Buffet=bʌf.ɪt\n", "pending");

        PronunciationHint upstreamHint = Assert.Single(upstream.SoundFiles.Single().ImportedPronunciations!);
        PronunciationHint pendingHint = Assert.Single(pending.SoundFiles.Single().ImportedPronunciations!);

        Assert.Equal("upstream:spells-mid-raid.txt:3", upstreamHint.Origin);
        Assert.Equal("pending:pending.txt:1", pendingHint.Origin);
    }
}
