// The download folders of tests/interfaces/web/fixtures.py, by the names the pages show
// (README.md, "Development").
export const READY = 'Steve Reich - Drumming'
export const WARNED = 'Steve Reich - Music for 18 Musicians'
export const REPLACING = 'Steve Reich - Different Trains'
export const INCOMPLETE = 'Terry Riley - In C'
export const UNIDENTIFIED = 'Kraftwerk - Ralf und Florian'
export const OVERRIDABLE = 'Tangerine Dream - Phaedra'
export const INFECTED = 'Cluster - Zuckerzeit'
export const UNDECODABLE = 'Café Tacvba - Re'
// A folder whose lookup cache file cannot be read.
export const SKIPPED = 'Popol Vuh - Hosianna Mantra'
// A failed release, in no catalog, whose name, failed checks, and check error are long.
export const LONG =
    'The Hilliard Ensemble [ECM New Series 1385] (2024 Remaster) [24-96 FLAC] {Deluxe Edition, Bonus Tracks} - Perotin Leonin'

// The importable folders in table order: the server sorts the names' bytes.
export const IMPORTABLE = [
    UNDECODABLE,
    INFECTED,
    UNIDENTIFIED,
    REPLACING,
    READY,
    WARNED,
    OVERRIDABLE,
    INCOMPLETE,
    LONG,
]
export const NOT_IMPORTABLE = ['Café Tacvba - Re (scans)', SKIPPED, 'Untitled']

export const READY_RELEASES = [UNDECODABLE, REPLACING, READY, WARNED]
export const UNIDENTIFIED_RELEASES = [UNIDENTIFIED]
export const FAILED_RELEASES = [INFECTED, OVERRIDABLE, INCOMPLETE, LONG]

// The ID that identifies UNIDENTIFIED.
export const UNIDENTIFIED_ID = 'rel-ralf'
