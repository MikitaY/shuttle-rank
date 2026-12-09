using System.Text;
using System.Text.Json;
using SR.Core;
using SR.Scraper;

Console.OutputEncoding = Encoding.UTF8;

var refresh = args.Contains("--refresh");
var root = FindRoot();
var cfg = AppConfig.Load(Path.Combine(root, "config.json"));

using var client = new TournamentClient(cfg, Path.Combine(root, "data", "cache"), refresh);
var scraper = new Scraper(cfg, client);

var tournaments = await scraper.DiscoverTournamentsAsync();
Console.WriteLine($"Tournaments found: {tournaments.Count}");

var league = new LeagueData();
foreach (var t in tournaments)
{
    Console.WriteLine($"  {t.Date}  {t.Name}");
    var matches = await scraper.ParseMatchesAsync(t);

    // Group draws (drawName -> drawId) used to fetch standings.
    var groupDraws = new Dictionary<string, int>();
    foreach (var m in matches)
        if (!string.IsNullOrEmpty(m.Group) && m.DrawId is { } id)
            groupDraws[m.DrawName] = id;

    var standings = new Dictionary<string, List<Standing>>();
    foreach (var (drawName, drawId) in groupDraws)
        standings[drawName] = await scraper.ParseStandingsAsync(t, drawId);

    var unresolved = Scraper.ResolvePlaceholders(matches, standings);
    scraper.NormalizeNames(matches);

    var played = matches.Count(m => m.Sides.Any(s => s.Won));
    Console.WriteLine($"    matches: {matches.Count}, played: {played}, unresolved sides: {unresolved}");

    t.Matches = matches;
    league.Tournaments.Add(t);
}

// drivevolan.by: exported by hand into data/drivevolan (see tools/drivevolan/export.js).
var driveVolan = DriveVolanSource.Load(Path.Combine(root, "data", "drivevolan"));
Console.WriteLine($"drivevolan.by tournaments: {driveVolan.Count}");
foreach (var t in driveVolan)
{
    scraper.NormalizeNames(t.Matches);
    Console.WriteLine($"  {t.Date}  {t.Name}");
    Console.WriteLine($"    matches: {t.Matches.Count}, walkovers: {t.Matches.Count(m => m.Walkover)}");
    league.Tournaments.Add(t);
}

// Brest pair league: spreadsheets converted by tools/brest/convert_xlsx.py into data/brest.
var brest = DriveVolanSource.Load(Path.Combine(root, "data", "brest"), "brest-", Sources.Brest);
Console.WriteLine($"Brest league tournaments: {brest.Count}");
foreach (var t in brest)
{
    scraper.NormalizeNames(t.Matches);
    Console.WriteLine($"  {t.Date}  {t.Name}");
    Console.WriteLine($"    matches: {t.Matches.Count}, walkovers: {t.Matches.Count(m => m.Walkover)}");
    league.Tournaments.Add(t);
}

// Elo is path-dependent: all sources must be rated in one chronological sequence.
league.Tournaments = league.Tournaments.OrderBy(t => t.Date ?? "", StringComparer.Ordinal).ToList();

// Intermediate league.json (for debugging; not committed to the repository).
var leaguePath = Path.Combine(root, "data", "league.json");
Directory.CreateDirectory(Path.GetDirectoryName(leaguePath)!);
await WriteJsonAsync(leaguePath, league);
Console.WriteLine($"Written: {leaguePath}");

// Ratings -> frontend data.
var ratings = new RatingEngine(cfg).Compute(league);
ratings.Updated = DateTime.UtcNow.ToString("yyyy-MM-dd");
var ratingsPath = Path.Combine(root, "web", "public", "data", "ratings.json");
Directory.CreateDirectory(Path.GetDirectoryName(ratingsPath)!);
await WriteJsonAsync(ratingsPath, ratings, Json.Compact);
Console.WriteLine($"Players: {ratings.Players.Count}. Written: {ratingsPath}");

// Plain tables (HTML/CSV/JSON) for anyone who pulls ratings off the site with a script.
var exportDir = Path.Combine(root, "web", "public", "export");
Export.Write(exportDir, ratings);
Console.WriteLine($"Written: {exportDir}");

Console.WriteLine("\nTop 10 by Elo (overall):");
for (var i = 0; i < Math.Min(10, ratings.Players.Count); i++)
{
    var p = ratings.Players[i];
    Console.WriteLine($"{i + 1,3}. {p.Name,-30} {p.Elo["overall"],7:F1}  "
        + $"lvl {p.LevelLabel ?? "-",-7}  {p.Wins}-{p.Losses}  pts {p.Points:F0}");
}

return;

static async Task WriteJsonAsync<T>(string path, T value, JsonSerializerOptions? options = null)
{
    var json = JsonSerializer.Serialize(value, options ?? Json.Options);
    await File.WriteAllTextAsync(path, json, new UTF8Encoding(false));
}

// Finds the repository root — the directory that contains config.json.
static string FindRoot()
{
    foreach (var start in new[] { Directory.GetCurrentDirectory(), AppContext.BaseDirectory })
    {
        var dir = new DirectoryInfo(start);
        while (dir != null)
        {
            if (File.Exists(Path.Combine(dir.FullName, "config.json"))) return dir.FullName;
            dir = dir.Parent;
        }
    }
    throw new InvalidOperationException("config.json not found at the repository root.");
}
