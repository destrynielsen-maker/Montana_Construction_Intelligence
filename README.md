# Montana Construction Intelligence

Great Falls' [official Building Permit Statistics](https://greatfallsmt.gov/626/Building-Permit-Statistics) includes monthly row-level permit fee listings. The collector reads the latest two complete published issue months for new primary single-family homes and multifamily buildings. Published evidence links open the relevant report page. Use the source-health coverage dates to see which months have been published.

The first collector covers Bozeman. City of Bozeman building permits in the City's new-residential work category with an explicit issue date. Covers the 1–2 family class, which includes new accessory dwelling units, and the multifamily building class. Supplemental trades, commercial work and the rest of Gallatin County are outside this configuration.

The [City of Kalispell Current Year Building Permits map](https://services6.arcgis.com/o8tYBvi7zCbkyszZ/arcgis/rest/services/Building_Permits/FeatureServer/1) adds new primary residences from the city's SFR-NEW work class in a 30-day window. That class includes some attached townhouses. The collector preserves the city's issue date as published and reports Kalispell's source health separately.

[Missoula’s Permit Atlas](https://www.ci.missoula.mt.us/3268/Research-a-Property) adds a 45-day sample of currently issued residential primary permits with explicit `NEW TOWNHOME` work descriptions. The [city's October and November 2026 reports](https://www.ci.missoula.mt.us/Archive.aspx?AMID=191) independently confirmed the reported issue dates. The classification stays broad residential because the Atlas leaves detached or attached subtype, unit count and builder unverified. Records remain available after a later status change.

Billings collects verified new-building permits from the City's [weekly issued-permit reports](https://www.billingsmt.gov/Archive.aspx). Each PDF must match its printed permit total. The collector uses the official Date Issued column, preserves individual permit numbers for separate buildings, and qualifies commercial records only where the City description confirms ground-up work. The dashboard permit detail links to the official weekly report. Source health shows the report's latest issue date separately from the latest qualifying date.

- [Dashboard](https://destrynielsen-maker.github.io/Montana_Construction_Intelligence/)
- [Permit JSON](https://destrynielsen-maker.github.io/Montana_Construction_Intelligence/data/permits.json)
- [Permit CSV](https://destrynielsen-maker.github.io/Montana_Construction_Intelligence/data/permits.csv)
- [Source health](https://destrynielsen-maker.github.io/Montana_Construction_Intelligence/data/sources.json)
- [Source health CSV](https://destrynielsen-maker.github.io/Montana_Construction_Intelligence/data/source-health.csv)
- [New construction RSS](https://destrynielsen-maker.github.io/Montana_Construction_Intelligence/feeds/new-construction.xml)

Read source health for the latest official issue date, last collection attempt, and last successful refresh. The dashboard shows issuer-level coverage. Stable identities use state, issuing jurisdiction, and the official permit number.

Pull requests run read-only source checks. Production runs persist retained data and report collection failures without clearing history.
