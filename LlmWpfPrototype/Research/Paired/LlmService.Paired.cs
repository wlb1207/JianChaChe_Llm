using System.IO;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services;

// Only a SectionLabWindow opened by the existing shell receives this service.
// Never construct a second client from settings or look for credentials during preview.
public sealed partial class LlmService
{
    internal sealed record DesignRoute(string Model,string Host,string Identity);

    internal DesignRoute? DesignTarget()
    {
        var mode=NormalizeMode(_options.Mode);
        if(mode is not (CloudMode or LocalMode) || string.IsNullOrWhiteSpace(_options.Model)
            || !Regex.IsMatch(_options.Model,@"\A(?:chatgpt|gpt)-[a-z0-9._-]{1,48}\z",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant)
            || string.IsNullOrWhiteSpace(_options.ApiBaseUrl)
            || !Uri.TryCreate(BuildChatCompletionsUrl(_options.ApiBaseUrl),UriKind.Absolute,out var uri)
            || uri.UserInfo.Length>0 || uri.Query.Length>0 || uri.Fragment.Length>0
            || (uri.Scheme!=Uri.UriSchemeHttps && !(mode==LocalMode && uri.IsLoopback && uri.Scheme==Uri.UriSchemeHttp)))
            return null;
        if(!string.Equals(_options.Provider,OpenAiProvider,StringComparison.OrdinalIgnoreCase) &&
           !string.Equals(_options.Provider,OpenAiCompatibleProvider,StringComparison.OrdinalIgnoreCase))return null;
        return new(_options.Model,uri.Authority,ChatGptVehicleChoice.Hash(LocalKnowledgePolicyIdentity()));
    }

    internal async Task<string> RequestDesignOnceAsync(DesignRoute expected,string instructions,
        string numbers,Action<string> delta,CancellationToken ct)
    {
        if(DesignTarget()!=expected)throw new InvalidDataException("模型配置已变，请重新预览。");
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(Math.Max(1,_options.TimeoutSeconds)));
        // Reuse the platform Agent payload, key resolver and streaming parser. The
        // existing no-redirect client avoids forwarding numeric input to a second host.
        return await CompleteAgentPromptCoreAsync(instructions,numbers,null,delta,timeout.Token,
            _localKnowledgeHttpClient,redactErrors:true);
    }
}
