namespace SR.Core;

/// <summary>Tournament sources. Every match counts towards the overall cross-category
/// rating; the sources in <see cref="Rated"/> also get a cross-category rating of their own.</summary>
public static class Sources
{
    /// <summary>Minsk Badminton League — the organizer's tournaments on tournamentsoftware.</summary>
    public const string Mbl = "mbl";
    /// <summary>drivevolan.by individual tournaments.</summary>
    public const string DriveVolan = "drivevolan";
    /// <summary>Brest events: tournamentsoftware one-offs and the pair league spreadsheets.</summary>
    public const string Brest = "brest";
    /// <summary>One-off events that belong to none of the above (republican competitions…):
    /// overall rating only.</summary>
    public const string Other = "other";

    /// <summary>Sources with a separate rating, in display order.</summary>
    public static readonly string[] Rated = [Mbl, DriveVolan, Brest];
}
