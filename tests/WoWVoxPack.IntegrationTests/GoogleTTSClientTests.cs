using Google.Cloud.TextToSpeech.V1;
using Google.Protobuf;

using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;

using WoWVoxPack.TTS;

using Xunit.Abstractions;

namespace WoWVoxPack.IntegrationTests;

public class GoogleTTSClientTests
{
    public GoogleTTSClientTests(ITestOutputHelper output)
    {
        Output = output;
    }

    private ITestOutputHelper Output { get; }

    [PaidTtsFact]
    public async Task SynthesizeAsync_Should_ReturnAudioContent()
    {
        IServiceCollection services = new ServiceCollection()
            .AddLogging(builder => builder.AddXUnit(Output))
            .AddTextToSpeechClient()
            .AddSingleton<GoogleTtsClient>();

        GoogleTtsClient client = services.BuildServiceProvider().GetRequiredService<GoogleTtsClient>();

        ByteString audioContent = await client.SynthesizeAsync(new SynthesisInput { Text = "Hello, World!" },
            new TtsSettings { Voice = VoiceName.Default });

        Assert.NotNull(audioContent);

        Output.WriteLine($"Audio content length: {audioContent.Length}");
        Output.WriteLine(audioContent.ToBase64());
    }
}
