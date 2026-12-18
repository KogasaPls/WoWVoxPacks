using System.Reflection;
using System.Threading.RateLimiting;

using Google.Api.Gax.Grpc;
using Google.Cloud.TextToSpeech.V1;
using Google.Protobuf;

using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;

using WoWVoxPack.TTS;

namespace WoWVoxPack.UnitTests;

/// <summary>
/// Pins the request sent to Google for each kind of sound the build renders. Changing a field
/// the client sets itself re-renders nothing: only new or changed sounds would get the new
/// request, leaving a pack silently mixed. These tests are the only guard.
/// Rates and pitch are floats widened to the proto's doubles, so 1.2f goes out as
/// 1.2000000476837158; the expected requests are written the same way on purpose.
/// </summary>
public class GoogleTtsProviderTests
{
    private static TtsSettings Neural2C => new() { Voice = VoiceName.Neural2_C };

    [Fact]
    public async Task GetAudioContentAsync_SendsPlainText()
    {
        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("fixate.ogg", text: "Fixate on you"),
            new TtsSettings { Voice = VoiceName.Neural2_C, SpeakingRate = 1.2f });

        Assert.Equal(
            new SynthesizeSpeechRequest
            {
                Input = new SynthesisInput { Text = "Fixate on you" },
                Voice = new VoiceSelectionParams { LanguageCode = "en-US", Name = "en-US-Neural2-C" },
                AudioConfig = new AudioConfig
                {
                    AudioEncoding = AudioEncoding.Linear16,
                    EffectsProfileId = { "headphone-class-device" },
                    SpeakingRate = 1.2f,
                    SampleRateHertz = 44100,
                    Pitch = 0
                }
            },
            request);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsSsml()
    {
        const string ssml = "<speak>Soak <break time=\"200ms\"/> now</speak>";

        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("soak.ogg", ssml: ssml),
            new TtsSettings { Voice = VoiceName.Studio_Q, SpeakingRate = 1.1f });

        Assert.Equal(
            new SynthesizeSpeechRequest
            {
                Input = new SynthesisInput { Ssml = ssml },
                Voice = new VoiceSelectionParams { LanguageCode = "en-US", Name = "en-US-Studio-Q" },
                AudioConfig = new AudioConfig
                {
                    AudioEncoding = AudioEncoding.Linear16,
                    EffectsProfileId = { "headphone-class-device" },
                    SpeakingRate = 1.1f,
                    SampleRateHertz = 44100,
                    Pitch = 0
                }
            },
            request);
    }

    [Fact]
    public async Task GetAudioContentAsync_PrefersSsml_WhenBothAreSet()
    {
        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("soak.ogg", text: "Soak", ssml: "<speak>Soak</speak>"),
            new TtsSettings { Voice = VoiceName.Neural2_C });

        Assert.Equal(new SynthesisInput { Ssml = "<speak>Soak</speak>" }, request.Input);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsCustomPronunciations()
    {
        Pronunciation[] pronunciations =
        [
            new("Xal'atath", "ʃɑːlɑːtɑːθ"),
            new("Ansurek", "ˈænsʊɹɛk")
        ];

        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("xalatath.ogg", text: "Xal'atath and Ansurek", pronunciations: pronunciations),
            new TtsSettings { Voice = VoiceName.Wavenet_E, SpeakingRate = 1.1f });

        Assert.Equal(
            new SynthesizeSpeechRequest
            {
                Input = new SynthesisInput
                {
                    Text = "Xal'atath and Ansurek",
                    CustomPronunciations = new CustomPronunciations
                    {
                        Pronunciations =
                        {
                            new CustomPronunciationParams
                            {
                                Phrase = "Xal'atath",
                                PhoneticEncoding = CustomPronunciationParams.Types.PhoneticEncoding.Ipa,
                                Pronunciation = "ʃɑːlɑːtɑːθ"
                            },
                            new CustomPronunciationParams
                            {
                                Phrase = "Ansurek",
                                PhoneticEncoding = CustomPronunciationParams.Types.PhoneticEncoding.Ipa,
                                Pronunciation = "ˈænsʊɹɛk"
                            }
                        }
                    }
                },
                Voice = new VoiceSelectionParams { LanguageCode = "en-US", Name = "en-US-Wavenet-E" },
                AudioConfig = new AudioConfig
                {
                    AudioEncoding = AudioEncoding.Linear16,
                    EffectsProfileId = { "headphone-class-device" },
                    SpeakingRate = 1.1f,
                    SampleRateHertz = 44100,
                    Pitch = 0
                }
            },
            request);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsEverySetting()
    {
        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("soak.ogg", ssml: "<speak>Soak</speak>"),
            new TtsSettings
            {
                Voice = VoiceName.Standard_D,
                LanguageCode = "en-GB",
                SpeakingRate = 0.9f,
                Pitch = -2.5f,
                SampleRateHertz = 24000
            });

        Assert.Equal(
            new SynthesizeSpeechRequest
            {
                Input = new SynthesisInput { Ssml = "<speak>Soak</speak>" },
                Voice = new VoiceSelectionParams { LanguageCode = "en-GB", Name = "en-US-Standard-D" },
                AudioConfig = new AudioConfig
                {
                    AudioEncoding = AudioEncoding.Linear16,
                    EffectsProfileId = { "headphone-class-device" },
                    SpeakingRate = 0.9f,
                    SampleRateHertz = 24000,
                    Pitch = -2.5f
                }
            },
            request);
    }

    [Fact]
    public async Task GetAudioContentAsync_ReturnsTheAudioAsWav()
    {
        RecordingTextToSpeechClient client = new([1, 2, 3]);
        await using GoogleTtsClient ttsClient = new(NullLogger<GoogleTtsClient>.Instance, client);

        TtsResponse response = await new GoogleTtsProvider(ttsClient).GetAudioContentAsync(
            new SoundFile("soak.ogg", text: "Soak"), new TtsSettings { Voice = VoiceName.Neural2_C });

        Assert.Equal([1, 2, 3], response.AudioContent);
        Assert.Equal(AudioFormat.Wav, response.Format);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsText_ThatJsonFormattingWouldReject()
    {
        // Protobuf's JSON formatter throws on a lone surrogate; logging must not format the input.
        RecordingTextToSpeechClient client = new([0]);
        await using GoogleTtsClient ttsClient = new(new FormattingLogger(), client);

        await new GoogleTtsProvider(ttsClient).GetAudioContentAsync(
            new SoundFile("soak.ogg", text: "ab\uD800cd"), Neural2C);

        Assert.Equal(new SynthesisInput { Text = "ab\uD800cd" }, Assert.Single(client.Requests).Input);
    }

    [Fact]
    public async Task GetAudioContentAsync_TakesOnePermitBeforeEachRequest()
    {
        RecordingTextToSpeechClient client = new([0]);
        await using GoogleTtsClient ttsClient = new(NullLogger<GoogleTtsClient>.Instance, client);
        RateLimiter limiter = RateLimiterOf(ttsClient);
        List<RateLimiterStatistics> atRequest = [];
        client.OnRequest = () => atRequest.Add(limiter.GetStatistics()!);
        GoogleTtsProvider provider = new(ttsClient);

        await provider.GetAudioContentAsync(new SoundFile("a.ogg", text: "A"), Neural2C);
        await provider.GetAudioContentAsync(new SoundFile("b.ogg", text: "B"), Neural2C);

        Assert.Equal([1L, 2L], atRequest.Select(statistics => statistics.TotalSuccessfulLeases));

        // The bucket starts full at 400 and refills once a second, well after the first request.
        Assert.Equal(399, atRequest[0].CurrentAvailablePermits);
        Assert.Equal(2, limiter.GetStatistics()!.TotalSuccessfulLeases);
    }

    [Fact]
    public async Task GetAudioContentAsync_PassesItsTokenToTheApi()
    {
        using CancellationTokenSource cancellation = new();
        RecordingTextToSpeechClient client = new([0]);
        await using GoogleTtsClient ttsClient = new(NullLogger<GoogleTtsClient>.Instance, client);

        await new GoogleTtsProvider(ttsClient).GetAudioContentAsync(
            new SoundFile("soak.ogg", text: "Soak"), Neural2C, cancellation.Token);

        Assert.Equal(cancellation.Token, Assert.Single(client.Tokens));
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsNothing_WhenAlreadyCancelled()
    {
        RecordingTextToSpeechClient client = new([0]);
        await using GoogleTtsClient ttsClient = new(NullLogger<GoogleTtsClient>.Instance, client);

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            new GoogleTtsProvider(ttsClient).GetAudioContentAsync(
                new SoundFile("soak.ogg", text: "Soak"), Neural2C, new CancellationToken(canceled: true)));

        Assert.Empty(client.Requests);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsNothing_WhenCancelledWhileWaitingForAPermit()
    {
        RecordingTextToSpeechClient client = new([0]);
        await using GoogleTtsClient ttsClient = new(NullLogger<GoogleTtsClient>.Instance, client);
        RateLimiter limiter = RateLimiterOf(ttsClient);
        using RateLimitLease everyPermit = limiter.AttemptAcquire(400);
        Assert.True(everyPermit.IsAcquired);

        // Queued ahead of the render and needing a full bucket, so refills cannot release the render.
        Task<RateLimitLease> ahead = limiter.AcquireAsync(400).AsTask();
        Assert.False(ahead.IsCompleted);

        using CancellationTokenSource cancellation = new();
        Task<TtsResponse> render = new GoogleTtsProvider(ttsClient).GetAudioContentAsync(
            new SoundFile("soak.ogg", text: "Soak"), Neural2C, cancellation.Token);
        Assert.False(render.IsCompleted);

        await cancellation.CancelAsync();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => render.WaitAsync(TimeSpan.FromSeconds(5)));
        Assert.Empty(client.Requests);
    }

    [Fact]
    public async Task GetAudioContentAsync_Throws_WhenNeitherTextNorSsmlIsSet()
    {
        RecordingTextToSpeechClient client = new([0]);
        await using GoogleTtsClient ttsClient = new(NullLogger<GoogleTtsClient>.Instance, client);

        await Assert.ThrowsAsync<ArgumentException>(() =>
            new GoogleTtsProvider(ttsClient).GetAudioContentAsync(new SoundFile("soak.ogg"), Neural2C));

        Assert.Empty(client.Requests);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsCustomPronunciationsWithSsml()
    {
        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("ansurek.ogg", ssml: "<speak>Ansurek</speak>",
                pronunciations: [new Pronunciation("Ansurek", "ˈænsʊɹɛk")]),
            Neural2C);

        Assert.Equal(
            Neural2CRequest(new SynthesisInput
            {
                Ssml = "<speak>Ansurek</speak>",
                CustomPronunciations = new CustomPronunciations
                {
                    Pronunciations =
                    {
                        new CustomPronunciationParams
                        {
                            Phrase = "Ansurek",
                            PhoneticEncoding = CustomPronunciationParams.Types.PhoneticEncoding.Ipa,
                            Pronunciation = "ˈænsʊɹɛk"
                        }
                    }
                }
            }),
            request);
    }

    [Fact]
    public async Task GetAudioContentAsync_AttachesNoCustomPronunciations_WhenTheListIsEmpty()
    {
        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("soak.ogg", text: "Soak") { Pronunciations = [] }, Neural2C);

        Assert.Equal(Neural2CRequest(new SynthesisInput { Text = "Soak" }), request);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsTextUntrimmed()
    {
        SynthesizeSpeechRequest request = await SendAsync(new SoundFile("soak.ogg", text: " Soak \n"), Neural2C);

        Assert.Equal(Neural2CRequest(new SynthesisInput { Text = " Soak \n" }), request);
    }

    [Fact]
    public async Task GetAudioContentAsync_SendsSsmlUntrimmed()
    {
        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("soak.ogg", ssml: " <speak>Soak</speak>\n"), Neural2C);

        Assert.Equal(Neural2CRequest(new SynthesisInput { Ssml = " <speak>Soak</speak>\n" }), request);
    }

    [Fact]
    public async Task GetAudioContentAsync_PrefersWhitespaceOnlySsml_OverText()
    {
        SynthesizeSpeechRequest request = await SendAsync(
            new SoundFile("soak.ogg", text: "Soak", ssml: "  "), Neural2C);

        Assert.Equal(Neural2CRequest(new SynthesisInput { Ssml = "  " }), request);
    }

    private static SynthesizeSpeechRequest Neural2CRequest(SynthesisInput input) => new()
    {
        Input = input,
        Voice = new VoiceSelectionParams { LanguageCode = "en-US", Name = "en-US-Neural2-C" },
        AudioConfig = new AudioConfig
        {
            AudioEncoding = AudioEncoding.Linear16,
            EffectsProfileId = { "headphone-class-device" },
            SpeakingRate = 1,
            SampleRateHertz = 44100,
            Pitch = 0
        }
    };

    private static RateLimiter RateLimiterOf(GoogleTtsClient client) =>
        (RateLimiter)typeof(GoogleTtsClient)
            .GetField("_rateLimiter", BindingFlags.Instance | BindingFlags.NonPublic)!
            .GetValue(client)!;

    private static async Task<SynthesizeSpeechRequest> SendAsync(SoundFile soundFile, TtsSettings settings)
    {
        RecordingTextToSpeechClient client = new([0]);
        await using GoogleTtsClient ttsClient = new(NullLogger<GoogleTtsClient>.Instance, client);

        await new GoogleTtsProvider(ttsClient).GetAudioContentAsync(soundFile, settings);

        return Assert.Single(client.Requests);
    }

    /// <summary>Records each request and answers with fixed audio, without any network.</summary>
    private sealed class RecordingTextToSpeechClient(byte[] audio) : TextToSpeechClient
    {
        public List<SynthesizeSpeechRequest> Requests { get; } = [];

        public List<CancellationToken?> Tokens { get; } = [];

        public Action? OnRequest { get; set; }

        public override Task<SynthesizeSpeechResponse> SynthesizeSpeechAsync(SynthesizeSpeechRequest request,
            CallSettings? callSettings = null)
        {
            OnRequest?.Invoke();
            Requests.Add(request.Clone());
            Tokens.Add(callSettings?.CancellationToken);
            return Task.FromResult(new SynthesizeSpeechResponse { AudioContent = ByteString.CopyFrom(audio) });
        }
    }

    /// <summary>Formats every message, as a console logger would.</summary>
    private sealed class FormattingLogger : ILogger<GoogleTtsClient>
    {
        public IDisposable? BeginScope<TState>(TState state)
            where TState : notnull => null;

        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception,
            Func<TState, Exception?, string> formatter) => _ = formatter(state, exception);
    }
}
