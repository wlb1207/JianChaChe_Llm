using System.IO;
using System.Text.RegularExpressions;

namespace LlmWpfPrototype.Services.Rag;

public sealed class KeywordRagService
{
    private const string VerifiedMarkdownIndexVersion = "multi-standard-kb-v4";
    private static readonly Regex HeadingRegex = new(@"^\s*第.+[章节]\s+.+$", RegexOptions.Compiled);
    private static readonly Regex TokenRegex = new(@"[\u4e00-\u9fa5]{2,}|[A-Za-z0-9/\-\.]{2,}", RegexOptions.Compiled);
    private readonly KnowledgeBaseLoader _knowledgeBaseLoader;

    public KeywordRagService(KnowledgeBaseLoader knowledgeBaseLoader)
    {
        _knowledgeBaseLoader = knowledgeBaseLoader;
    }

    public bool LastBuiltFromVerifiedMarkdown { get; private set; }

    public int LastVerifiedMarkdownChunkCount { get; private set; }

    public bool LastFallbackToKnowledgeBaseText { get; private set; }

    public IReadOnlyList<RagDocumentChunk> EnsureIndex()
    {
        LastBuiltFromVerifiedMarkdown = false;
        LastVerifiedMarkdownChunkCount = 0;
        LastFallbackToKnowledgeBaseText = false;

        if (_knowledgeBaseLoader.TryLoadAllKnowledgeDocuments(out var multiDocuments, out _, out var fingerprint, out _))
        {
            var loadedDocuments = multiDocuments
                .Where(item => item.MarkdownLoaded && !string.IsNullOrWhiteSpace(item.Markdown))
                .ToList();

            if (loadedDocuments.Count > 0)
            {
                var kbRootPath = _knowledgeBaseLoader.ResolveKnowledgeBaseRootPath();
                var sourceDocumentPath = $"{kbRootPath}|{VerifiedMarkdownIndexVersion}|{fingerprint}";
                var existingMultiIndex = _knowledgeBaseLoader.LoadIndexOrEmpty();
                if (existingMultiIndex.Chunks.Count > 0 &&
                    string.Equals(existingMultiIndex.SourceDocumentPath, sourceDocumentPath, StringComparison.OrdinalIgnoreCase))
                {
                    LastBuiltFromVerifiedMarkdown = existingMultiIndex.Chunks.Any(chunk => !string.IsNullOrWhiteSpace(chunk.RuleId));
                    LastVerifiedMarkdownChunkCount = existingMultiIndex.Chunks.Count(chunk => !string.IsNullOrWhiteSpace(chunk.RuleId));
                    LastFallbackToKnowledgeBaseText = false;
                    return existingMultiIndex.Chunks;
                }

                var multiChunks = BuildMultiStandardRuleChunks(loadedDocuments);
                _knowledgeBaseLoader.SaveIndex(new KnowledgeBaseLoader.RagIndexDocument
                {
                    SourceDocumentPath = sourceDocumentPath,
                    GeneratedAtUtc = DateTime.UtcNow,
                    Chunks = multiChunks.ToList()
                });

                LastBuiltFromVerifiedMarkdown = true;
                LastVerifiedMarkdownChunkCount = multiChunks.Count;
                LastFallbackToKnowledgeBaseText = false;
                return multiChunks;
            }
        }

        if (_knowledgeBaseLoader.TryLoadVerifiedRuleDocuments(out var verifiedDocuments, out _))
        {
            var loadedVerifiedDocuments = verifiedDocuments
                .Where(item => item.MarkdownLoaded && !string.IsNullOrWhiteSpace(item.Markdown))
                .ToList();

            if (loadedVerifiedDocuments.Count > 0)
            {
                var verifiedSourcePath = _knowledgeBaseLoader.ResolveVerifiedKnowledgeBaseRootPath();
                var sourceDocumentPath = $"{verifiedSourcePath}|{VerifiedMarkdownIndexVersion}";
                var existingVerifiedIndex = _knowledgeBaseLoader.LoadIndexOrEmpty();
                if (existingVerifiedIndex.Chunks.Count > 0 &&
                    string.Equals(existingVerifiedIndex.SourceDocumentPath, sourceDocumentPath, StringComparison.OrdinalIgnoreCase))
                {
                    LastBuiltFromVerifiedMarkdown = existingVerifiedIndex.Chunks.Any(chunk => !string.IsNullOrWhiteSpace(chunk.RuleId));
                    LastVerifiedMarkdownChunkCount = existingVerifiedIndex.Chunks.Count(chunk => !string.IsNullOrWhiteSpace(chunk.RuleId));
                    LastFallbackToKnowledgeBaseText = false;
                    return existingVerifiedIndex.Chunks;
                }

                var verifiedChunks = BuildVerifiedRuleChunks(loadedVerifiedDocuments);
                _knowledgeBaseLoader.SaveIndex(new KnowledgeBaseLoader.RagIndexDocument
                {
                    SourceDocumentPath = sourceDocumentPath,
                    GeneratedAtUtc = DateTime.UtcNow,
                    Chunks = verifiedChunks.ToList()
                });

                LastBuiltFromVerifiedMarkdown = true;
                LastVerifiedMarkdownChunkCount = verifiedChunks.Count;
                LastFallbackToKnowledgeBaseText = false;
                return verifiedChunks;
            }
        }

        LastFallbackToKnowledgeBaseText = true;
        if (!_knowledgeBaseLoader.TryLoadKnowledgeBaseText(out var text, out _))
        {
            _knowledgeBaseLoader.EnsureRagIndexFile();
            return [];
        }

        var existingIndex = _knowledgeBaseLoader.LoadIndexOrEmpty();
        var sourcePath = _knowledgeBaseLoader.ResolveKnowledgeBaseTextPath();
        if (existingIndex.Chunks.Count > 0 &&
            string.Equals(existingIndex.SourceDocumentPath, sourcePath, StringComparison.OrdinalIgnoreCase))
        {
            LastBuiltFromVerifiedMarkdown = existingIndex.Chunks.Any(chunk => !string.IsNullOrWhiteSpace(chunk.RuleId));
            LastVerifiedMarkdownChunkCount = existingIndex.Chunks.Count(chunk => !string.IsNullOrWhiteSpace(chunk.RuleId));
            return existingIndex.Chunks;
        }

        _knowledgeBaseLoader.TryLoadKeyRules(out var rules, out _);
        var chunks = BuildChunks(text, Path.GetFileName(sourcePath), rules);
        _knowledgeBaseLoader.SaveIndex(new KnowledgeBaseLoader.RagIndexDocument
        {
            SourceDocumentPath = sourcePath,
            GeneratedAtUtc = DateTime.UtcNow,
            Chunks = chunks.ToList()
        });

        return chunks;
    }

    public const double Bm25K1 = 1.5;
    public const double Bm25B = 0.75;
    private static readonly Regex ExplicitStandardNumberRegex = new(
        @"(?:GB|JT|JTG|JB|NB|YB)\s*[/／]?\s*T?\s*(?<num>\d{3,5})",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    public IReadOnlyList<RagSearchResult> Search(string query, int topK)
    {
        if (string.IsNullOrWhiteSpace(query) || topK <= 0)
        {
            return [];
        }

        var chunks = EnsureIndex();
        var queryTokens = BuildWeightedQueryTokens(query).ToList();
        if (queryTokens.Count == 0 || chunks.Count == 0)
        {
            return [];
        }

        var isFigureQuery = LocalKnowledgeEvidenceSelector.IsFigureLookupQuery(query);
        var explicitStdNums = ExplicitStandardNumberRegex.Matches(query)
            .Select(m => m.Groups["num"].Value)
            .Where(s => !string.IsNullOrWhiteSpace(s))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();
        var queryMentionsAl =
            query.Contains("铝", StringComparison.Ordinal) ||
            query.Contains("50429", StringComparison.OrdinalIgnoreCase) ||
            query.Contains("HAZ", StringComparison.OrdinalIgnoreCase) ||
            query.Contains("热影响区", StringComparison.Ordinal) ||
            query.Contains("电偶", StringComparison.Ordinal) ||
            query.Contains("6061", StringComparison.OrdinalIgnoreCase) ||
            query.Contains("6082", StringComparison.OrdinalIgnoreCase) ||
            query.Contains("5052", StringComparison.OrdinalIgnoreCase) ||
            query.Contains("5083", StringComparison.OrdinalIgnoreCase) ||
            query.Contains("3003", StringComparison.OrdinalIgnoreCase);

        // Precompute corpus length stats & per-token document frequencies for Okapi BM25 + field-weighted IDF
        var nDocs = chunks.Count;
        var docLengths = new double[nDocs];
        var sumLen = 0.0;
        for (var i = 0; i < nDocs; i++)
        {
            var len = Math.Max(1.0, chunks[i].Text.Length / 4.0);
            docLengths[i] = len;
            sumLen += len;
        }
        var avgDocLen = Math.Max(1.0, sumLen / nDocs);

        var idfMap = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
        foreach (var (token, _) in queryTokens)
        {
            if (idfMap.ContainsKey(token)) continue;
            var df = 0;
            for (var i = 0; i < nDocs; i++)
            {
                if (ChunkContainsToken(chunks[i], token))
                {
                    df++;
                }
            }
            idfMap[token] = Math.Log(1.0 + (nDocs - df + 0.5) / (df + 0.5));
        }

        return chunks
            .Select((chunk, idx) => ScoreChunkBm25(chunk, docLengths[idx], avgDocLen, queryTokens, idfMap, isFigureQuery, explicitStdNums, queryMentionsAl))
            .Where(result => result.Score > 0)
            .OrderByDescending(result => result.Score)
            .ThenBy(result => result.Chunk.Order)
            .Take(topK)
            .ToList();
    }

    private static IReadOnlyList<RagDocumentChunk> BuildChunks(
        string text,
        string sourceDocument,
        IReadOnlyList<KnowledgeBaseLoader.KnowledgeRuleItem> rules)
    {
        var paragraphs = text
            .Replace("\r\n", "\n", StringComparison.Ordinal)
            .Split(["\n\n"], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var chunks = new List<RagDocumentChunk>();
        var currentSection = string.Empty;
        var order = 0;

        foreach (var paragraph in paragraphs)
        {
            if (HeadingRegex.IsMatch(paragraph))
            {
                currentSection = paragraph.Trim();
            }

            var content = paragraph.Trim();
            if (string.IsNullOrWhiteSpace(content))
            {
                continue;
            }

            var keywords = Tokenize(content)
                .Concat(ExtractRuleKeywords(content, rules))
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .ToList();

            chunks.Add(new RagDocumentChunk
            {
                Id = $"chunk-{order + 1:D4}",
                SourceDocument = sourceDocument,
                Title = string.IsNullOrWhiteSpace(currentSection) ? sourceDocument : currentSection,
                Section = currentSection,
                Text = content,
                Order = order++,
                Keywords = keywords
            });
        }

        return chunks;
    }

    private static IReadOnlyList<RagDocumentChunk> BuildMultiStandardRuleChunks(
        IReadOnlyList<KnowledgeBaseLoader.MultiStandardRuleDocument> documents)
    {
        var chunks = new List<RagDocumentChunk>();
        var order = 0;

        foreach (var document in documents)
        {
            var rule = document.Rule;
            var markdown = document.Markdown.Trim();
            if (string.IsNullOrWhiteSpace(markdown))
            {
                continue;
            }

            var cleanStandardName = NormalizeStandardBaseName(document.StandardName);
            var keywords = BuildRuleSearchTerms(rule, markdown)
                .Concat([document.Standard, document.StandardName, cleanStandardName, document.PackId])
                .Where(term => !string.IsNullOrWhiteSpace(term))
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .ToList();

            chunks.Add(new RagDocumentChunk
            {
                Id = document.ChunkId,
                PackId = document.PackId,
                Standard = document.Standard,
                RuleId = rule.Id,
                SourceDocument = document.SourceDocument,
                Title = !string.IsNullOrWhiteSpace(rule.Topic) ? rule.Topic : rule.Title,
                Topic = rule.Topic,
                Clause = rule.Clause,
                Summary = rule.Summary,
                Section = rule.Clause,
                Text = markdown,
                Order = order++,
                Keywords = keywords,
                MustRequire = rule.MustRequire.ToList(),
                DoNotAnswerWithout = rule.DoNotAnswerWithout.ToList(),
                KeyLimits = rule.KeyLimits.ToList(),
                KeyFormulas = rule.KeyFormulas.ToList()
            });
        }

        return chunks;
    }

    private static IReadOnlyList<RagDocumentChunk> BuildVerifiedRuleChunks(
        IReadOnlyList<KnowledgeBaseLoader.VerifiedRuleDocument> verifiedDocuments)
    {
        var chunks = new List<RagDocumentChunk>();
        var order = 0;

        foreach (var document in verifiedDocuments)
        {
            var rule = document.Rule;
            var markdown = document.Markdown.Trim();
            if (string.IsNullOrWhiteSpace(markdown))
            {
                continue;
            }

            var keywords = BuildRuleSearchTerms(rule, markdown)
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .ToList();

            chunks.Add(new RagDocumentChunk
            {
                Id = $"verified-rule-{order + 1:D4}",
                RuleId = rule.Id,
                SourceDocument = rule.File,
                Title = !string.IsNullOrWhiteSpace(rule.Topic) ? rule.Topic : rule.Title,
                Topic = rule.Topic,
                Clause = rule.Clause,
                Summary = rule.Summary,
                Section = rule.Clause,
                Text = markdown,
                Order = order++,
                Keywords = keywords,
                MustRequire = rule.MustRequire.ToList(),
                DoNotAnswerWithout = rule.DoNotAnswerWithout.ToList(),
                KeyLimits = rule.KeyLimits.ToList(),
                KeyFormulas = rule.KeyFormulas.ToList()
            });
        }

        return chunks;
    }

    private static IEnumerable<string> ExtractRuleKeywords(
        string content,
        IReadOnlyList<KnowledgeBaseLoader.KnowledgeRuleItem> rules)
    {
        foreach (var rule in rules)
        {
            if (rule.Keywords.Any(keyword => content.Contains(keyword, StringComparison.OrdinalIgnoreCase)))
            {
                foreach (var keyword in rule.Keywords)
                {
                    yield return keyword;
                }

                if (!string.IsNullOrWhiteSpace(rule.Topic))
                {
                    yield return rule.Topic;
                }

                if (!string.IsNullOrWhiteSpace(rule.Title))
                {
                    yield return rule.Title;
                }

                if (!string.IsNullOrWhiteSpace(rule.Clause))
                {
                    yield return rule.Clause;
                }

                if (!string.IsNullOrWhiteSpace(rule.Summary))
                {
                    foreach (var token in Tokenize(rule.Summary))
                    {
                        yield return token;
                    }
                }

                foreach (var item in rule.MustRequire)
                {
                    yield return item;
                }

                foreach (var item in rule.DoNotAnswerWithout)
                {
                    yield return item;
                }

                foreach (var item in rule.KeyLimits)
                {
                    yield return item;
                }

                foreach (var item in rule.KeyFormulas)
                {
                    yield return item;
                }
            }
        }
    }

    internal static string NormalizeStandardBaseName(string? standardName)
    {
        if (string.IsNullOrWhiteSpace(standardName))
        {
            return string.Empty;
        }

        var trimmed = standardName.Trim();
        var parenIdx = trimmed.IndexOfAny(['（', '(']);
        return (parenIdx > 0 ? trimmed[..parenIdx] : trimmed).Trim();
    }

    private static bool ChunkContainsToken(RagDocumentChunk chunk, string token) =>
        chunk.Text.Contains(token, StringComparison.OrdinalIgnoreCase) ||
        (!string.IsNullOrWhiteSpace(chunk.Standard) && chunk.Standard.Contains(token, StringComparison.OrdinalIgnoreCase)) ||
        (!string.IsNullOrWhiteSpace(chunk.Title) && chunk.Title.Contains(token, StringComparison.OrdinalIgnoreCase)) ||
        (!string.IsNullOrWhiteSpace(chunk.Topic) && chunk.Topic.Contains(token, StringComparison.OrdinalIgnoreCase)) ||
        (!string.IsNullOrWhiteSpace(chunk.Summary) && chunk.Summary.Contains(token, StringComparison.OrdinalIgnoreCase)) ||
        (!string.IsNullOrWhiteSpace(chunk.Clause) && chunk.Clause.Contains(token, StringComparison.OrdinalIgnoreCase)) ||
        chunk.Keywords.Any(k => string.Equals(k, token, StringComparison.OrdinalIgnoreCase));

    private static int CountTokenOccurrences(string text, string token)
    {
        if (string.IsNullOrEmpty(text) || string.IsNullOrEmpty(token))
        {
            return 0;
        }

        var count = 0;
        var index = 0;
        while ((index = text.IndexOf(token, index, StringComparison.OrdinalIgnoreCase)) >= 0)
        {
            count++;
            index += token.Length;
            if (count >= 25) break; // saturation cap
        }
        return count;
    }

    private static RagSearchResult ScoreChunkBm25(
        RagDocumentChunk chunk,
        double docLen,
        double avgDocLen,
        IReadOnlyList<(string Token, double Weight)> queryTokens,
        IReadOnlyDictionary<string, double> idfMap,
        bool isFigureQuery,
        IReadOnlyList<string> explicitStdNums,
        bool queryMentionsAl)
    {
        var matchedKeywords = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var lenNorm = 1.0 - Bm25B + Bm25B * (docLen / avgDocLen);
        double score = 0;

        foreach (var (token, tokWeight) in queryTokens)
        {
            var idf = (idfMap.TryGetValue(token, out var w) ? w : 1.0) * tokWeight;

            var tfBody = CountTokenOccurrences(chunk.Text, token);
            if (tfBody > 0)
            {
                matchedKeywords.Add(token);
                score += idf * (tfBody * (Bm25K1 + 1.0)) / (tfBody + Bm25K1 * lenNorm);
            }

            if (!string.IsNullOrWhiteSpace(chunk.Standard) &&
                token.Length >= 3 &&
                chunk.Standard.Contains(token, StringComparison.OrdinalIgnoreCase))
            {
                matchedKeywords.Add(token);
                score += 3.2 * idf;
            }

            if (!string.IsNullOrWhiteSpace(chunk.Title) &&
                chunk.Title.Contains(token, StringComparison.OrdinalIgnoreCase))
            {
                matchedKeywords.Add(token);
                score += 2.0 * idf;
            }

            if (!string.IsNullOrWhiteSpace(chunk.Topic) &&
                chunk.Topic.Contains(token, StringComparison.OrdinalIgnoreCase))
            {
                matchedKeywords.Add(token);
                score += 2.0 * idf;
            }

            if (!string.IsNullOrWhiteSpace(chunk.Summary) &&
                chunk.Summary.Contains(token, StringComparison.OrdinalIgnoreCase))
            {
                matchedKeywords.Add(token);
                score += 1.2 * idf;
            }

            if (!string.IsNullOrWhiteSpace(chunk.Clause) &&
                chunk.Clause.Contains(token, StringComparison.OrdinalIgnoreCase))
            {
                matchedKeywords.Add(token);
                score += 1.0 * idf;
            }

            if (chunk.Keywords.Any(keyword => string.Equals(keyword, token, StringComparison.OrdinalIgnoreCase)))
            {
                matchedKeywords.Add(token);
                score += (token.Length >= 6 ? 4.2 : 1.8) * idf;
            }

            if (chunk.MustRequire.Any(item => item.Contains(token, StringComparison.OrdinalIgnoreCase)))
            {
                matchedKeywords.Add(token);
                score += 0.9 * idf;
            }

            if (chunk.DoNotAnswerWithout.Any(item => item.Contains(token, StringComparison.OrdinalIgnoreCase)))
            {
                matchedKeywords.Add(token);
                score += 0.7 * idf;
            }

            if (chunk.KeyLimits.Any(item => item.Contains(token, StringComparison.OrdinalIgnoreCase)))
            {
                matchedKeywords.Add(token);
                score += 1.0 * idf;
            }

            if (chunk.KeyFormulas.Any(item => item.Contains(token, StringComparison.OrdinalIgnoreCase)))
            {
                matchedKeywords.Add(token);
                score += 1.0 * idf;
            }
        }

        if (score > 0)
        {
            // Explicit standard-code authority multiplier: when user names e.g. "GB 50017", prioritize that standard decisively.
            if (explicitStdNums.Count > 0 && !string.IsNullOrWhiteSpace(chunk.Standard))
            {
                if (explicitStdNums.Any(num => chunk.Standard.Contains(num, StringComparison.OrdinalIgnoreCase)))
                {
                    score *= 2.6;
                }
            }

            // Domain-specificity damping: when user does NOT ask about aluminum, prevent aluminum-only GB 50429 from outranking primary steel/vehicle standards.
            if (!queryMentionsAl && !string.IsNullOrWhiteSpace(chunk.Standard) &&
                chunk.Standard.Contains("50429", StringComparison.OrdinalIgnoreCase))
            {
                score *= 0.60;
            }

            if (isFigureQuery && chunk.Text.Contains("/assets/", StringComparison.OrdinalIgnoreCase))
            {
                score += 4.5;
            }
        }

        return new RagSearchResult
        {
            Chunk = chunk,
            Score = Math.Round(score, 2),
            MatchedKeywords = matchedKeywords.ToList(),
            FromVerifiedMarkdown = !string.IsNullOrWhiteSpace(chunk.RuleId)
        };
    }

    private static IEnumerable<(string Token, double Weight)> BuildWeightedQueryTokens(string query)
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        foreach (var token in Tokenize(query))
        {
            if (seen.Add(token))
            {
                yield return (token, 1.0);
            }

            // Only generate damped 2-gram & 3-gram sub-tokens for long CJK phrases (>4 chars);
            // skip slicing alphanumeric/code tokens (e.g. "3811-2008") to avoid noisy 2-digit fragments.
            var isCjkPhrase = token.Length > 4 && token.All(ch => ch is >= '\u4e00' and <= '\u9fa5');
            if (isCjkPhrase)
            {
                for (var length = 2; length <= 3; length++)
                {
                    for (var index = 0; index <= token.Length - length; index++)
                    {
                        var ngram = token.Substring(index, length);
                        if (seen.Add(ngram))
                        {
                            yield return (ngram, 0.30);
                        }
                    }
                }
            }
        }
    }

    private static IEnumerable<string> BuildRuleSearchTerms(
        KnowledgeBaseLoader.KnowledgeRuleItem rule,
        string markdown)
    {
        foreach (var keyword in rule.Keywords)
        {
            yield return keyword;
        }

        if (!string.IsNullOrWhiteSpace(rule.Topic))
        {
            yield return rule.Topic;
        }

        if (!string.IsNullOrWhiteSpace(rule.Title))
        {
            yield return rule.Title;
        }

        if (!string.IsNullOrWhiteSpace(rule.Clause))
        {
            yield return rule.Clause;
        }

        if (!string.IsNullOrWhiteSpace(rule.Summary))
        {
            foreach (var token in Tokenize(rule.Summary))
            {
                yield return token;
            }
        }

        foreach (var item in rule.MustRequire)
        {
            yield return item;
        }

        foreach (var item in rule.DoNotAnswerWithout)
        {
            yield return item;
        }

        foreach (var item in rule.KeyLimits)
        {
            yield return item;
        }

        foreach (var item in rule.KeyFormulas)
        {
            yield return item;
        }

        foreach (var token in Tokenize(markdown))
        {
            yield return token;
        }
    }

    private static IEnumerable<string> Tokenize(string text)
    {
        return TokenRegex.Matches(text)
            .Select(match => match.Value.Trim())
            .Where(token => !string.IsNullOrWhiteSpace(token))
            .Distinct(StringComparer.OrdinalIgnoreCase);
    }
}
