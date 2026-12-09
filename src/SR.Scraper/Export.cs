using System.Net;
using System.Text;
using System.Text.Json;
using SR.Core;

namespace SR.Scraper;

/// <summary>Plain, machine-friendly copies of the cross-category ratings for people who pull
/// "name, rating, category" off the site: web/public/export/ holds a no-JavaScript HTML page
/// with one simple table per rating, a CSV per rating and one JSON with all of them. The Vue
/// app renders everything client-side, so scraping it needs a browser; these files don't.</summary>
public static class Export
{
    /// <summary>Overall rating key next to the per-source ones.</summary>
    public const string All = "all";

    // UI copy (Russian): rating titles on the export page and in the file list.
    private static readonly Dictionary<string, string> Titles = new()
    {
        [All] = "Общий",
        [Sources.Mbl] = "МБЛ",
        [Sources.DriveVolan] = "Драйвовый волан",
        [Sources.Brest] = "Брест",
    };

    /// <summary>Title of a rating; a source added to <see cref="Sources.Rated"/> without one
    /// shows its key instead of breaking the export.</summary>
    private static string Title(string key) => Titles.GetValueOrDefault(key, key);

    private sealed record Row(int Rank, string Name, string FirstName, string LastName, double Rating,
                              string Category, string? NextCategory, string Status, string Note,
                              bool Provisional, int Matches);

    public static void Write(string dir, RatingsOutput ratings)
    {
        Directory.CreateDirectory(dir);
        var confirmAt = ratings.UnifiedParams?.ProvisionalMatches ?? 10;

        var tables = new List<(string Key, List<Row> Rows)> { (All, Rows(ratings, p => p.Unified, confirmAt)) };
        foreach (var s in ratings.Sources)
            tables.Add((s, Rows(ratings, p => p.UnifiedBySource.GetValueOrDefault(s), confirmAt)));

        foreach (var (key, rows) in tables)
            File.WriteAllText(Path.Combine(dir, $"rating-{key}.csv"), Csv(rows), new UTF8Encoding(true));

        var json = new
        {
            Updated = ratings.Updated,
            Ratings = tables.ToDictionary(t => t.Key, t => t.Rows.Select(r => new
            {
                r.Rank, r.Name, r.FirstName, r.LastName, r.Rating, r.Category, r.NextCategory,
                r.Status, r.Note, r.Provisional, r.Matches,
            })),
        };
        File.WriteAllText(Path.Combine(dir, "rating.json"), JsonSerializer.Serialize(json, Json.Options),
                          new UTF8Encoding(false));

        File.WriteAllText(Path.Combine(dir, "index.html"), Html(tables, ratings.Updated, confirmAt),
                          new UTF8Encoding(false));
    }

    private static List<Row> Rows(RatingsOutput ratings, Func<PlayerOut, UnifiedOut?> pick, int confirmAt) =>
        ratings.Players
            .Select(p => (p, u: pick(p)))
            .Where(x => x.u != null)
            .OrderByDescending(x => x.u!.Rating)
            .ThenBy(x => x.p.Name, StringComparer.Create(new System.Globalization.CultureInfo("ru-RU"), false))
            .Select((x, i) =>
            {
                var (first, last) = SplitName(x.p.Name);
                var u = x.u!;
                return new Row(i + 1, x.p.Name, first, last, Math.Round(u.Rating), CategoryName(u.Category),
                               u.NextCategory != null ? CategoryName(u.NextCategory) : null,
                               u.Status, Note(u, confirmAt), u.Provisional, u.Matches);
            })
            .ToList();

    /// <summary>Our names are "Имя Фамилия"; anything after the first word is the surname.</summary>
    private static (string First, string Last) SplitName(string name)
    {
        var parts = name.Split(' ', 2, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        return parts.Length == 2 ? (parts[0], parts[1]) : (name, "");
    }

    // "M" is the Masters+ rung, shown as "М+" everywhere on the site.
    private static string CategoryName(string key) => key == "M" ? "М+" : key;

    /// <summary>Human-readable status (UI copy, Russian).</summary>
    private static string Note(UnifiedOut u, int confirmAt) => u.Status switch
    {
        "provisional" => $"предварительная, {u.Matches} из {confirmAt} матчей",
        "promotion" when u.NextCategory != null => $"переход в {CategoryName(u.NextCategory)}",
        "demotion" => "у нижней границы",
        _ => "",
    };

    private static string Csv(List<Row> rows)
    {
        var sb = new StringBuilder();
        sb.AppendLine("Место;Фамилия;Имя;Рейтинг;Категория;Статус;Матчей");
        foreach (var r in rows)
            sb.AppendLine(string.Join(';', r.Rank, Cell(r.LastName), Cell(r.FirstName), r.Rating,
                                      Cell(r.Category), Cell(r.Note), r.Matches));
        return sb.ToString();
    }

    private static string Cell(string s) =>
        s.Contains(';') || s.Contains('"') ? '"' + s.Replace("\"", "\"\"") + '"' : s;

    /// <summary>"2026-12-09" -> "09.12.2026".</summary>
    private static string FmtDate(string? iso) => iso == null ? "" : string.Join('.', iso.Split('-').Reverse());

    private static string Html(List<(string Key, List<Row> Rows)> tables, string? updated, int confirmAt)
    {
        static string E(string s) => WebUtility.HtmlEncode(s);
        var sb = new StringBuilder();
        sb.Append($$"""
            <!DOCTYPE html>
            <html lang="ru">
            <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Shuttle Rank BY — рейтинги таблицей</title>
            <style>
              body { font: 14px/1.4 system-ui, sans-serif; margin: 16px; color: #222; }
              table { border-collapse: collapse; margin-bottom: 32px; }
              th, td { border: 1px solid #ccc; padding: 3px 8px; text-align: left; }
              td.num { text-align: right; }
              nav a { margin-right: 12px; }
            </style>
            </head>
            <body>
            <h1>Сквозные рейтинги — простая таблица</h1>
            <p>Обновлено {{E(FmtDate(updated))}}. Та же информация, что на <a href="../">основной странице</a>,
            без оформления — удобно копировать в Excel или забирать скриптом. Категория с пометкой
            «предварительная» ещё не присвоена: у игрока меньше {{confirmAt}} матчей.</p>
            <p>Файлы: <a href="rating.json">rating.json</a> (все рейтинги)
            """);
        foreach (var (key, _) in tables)
            sb.Append($""", <a href="rating-{key}.csv">rating-{key}.csv</a>""");
        sb.Append("</p>\n<nav>");
        foreach (var (key, rows) in tables)
            sb.Append($"""<a href="#{key}">{E(Title(key))} ({rows.Count})</a>""");
        sb.Append("</nav>\n");

        foreach (var (key, rows) in tables)
        {
            sb.Append($"""
                <h2 id="{key}">{E(Title(key))}</h2>
                <table data-rating="{key}">
                <thead><tr><th>Место</th><th>Фамилия</th><th>Имя</th><th>Рейтинг</th><th>Категория</th><th>Статус</th><th>Матчей</th></tr></thead>
                <tbody>

                """);
            foreach (var r in rows)
                sb.Append($"""<tr><td class="num">{r.Rank}</td><td>{E(r.LastName)}</td><td>{E(r.FirstName)}</td><td class="num">{r.Rating}</td><td>{E(r.Category)}</td><td>{E(r.Note)}</td><td class="num">{r.Matches}</td></tr>""" + "\n");
            sb.Append("</tbody>\n</table>\n");
        }
        sb.Append("</body>\n</html>\n");
        return sb.ToString();
    }
}
