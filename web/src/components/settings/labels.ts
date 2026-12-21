// The words of a key that a label spells otherwise.
const WORDS: Readonly<Record<string, string>> = {
    db: 'dB',
    dbfs: 'dBFS',
    dir: 'directory',
    hz: 'Hz',
    id: 'ID',
    io: 'I/O',
    musicbrainz: 'MusicBrainz',
}
// The last words of a key that name its unit, which a label puts in parentheses.
const UNITS: ReadonlySet<string> = new Set(['days', 'db', 'dbfs', 'hz', 'seconds'])

// The label of each table, by dotted key; another table reads as its key.
const SECTIONS: Readonly<Record<string, string>> = {
    'paths': 'Paths',
    'share': 'Sharing',
    'share.targets': 'Share targets',
    'beets': 'beets',
    'lookup': 'Metadata lookup',
    'check': 'Checks',
    'import': 'Import',
    'vocabulary': 'Genres and categories',
    'resources': 'Resources',
    'logging': 'Logging',
    'output': 'Output',
    'web': 'Web app',
}

// The label of each option of an enum setting, by dotted key.
const OPTIONS: Readonly<Record<string, Readonly<Record<string, string>>>> = {
    'share.targets.*.links': { symlink: 'Symbolic link', hardlink: 'Hard link' },
    'resources.io_class': {
        'none': 'None',
        'best-effort': 'Best effort',
        'idle': 'Idle',
    },
    'logging.level': { DEBUG: 'Debug', INFO: 'Info', WARNING: 'Warning', ERROR: 'Error' },
    'web.theme': {
        studio: 'Studio',
        liner_notes: 'Liner notes',
        instrument_panel: 'Instrument panel',
    },
    'web.appearance': { light: 'Light', dark: 'Dark', system_default: 'System default' },
}

/** Returns the label of an option of the enum at a dotted key, or the option itself. */
export function optionLabel(key: string, option: string): string {
    return OPTIONS[key]?.[option] ?? option
}

/** Returns the label of a config.toml key: `min_sample_rate_hz` reads "Min sample rate (Hz)". */
export function settingLabel(key: string): string {
    const words = key.split('_').filter(word => word !== '')
    const last = words.at(-1)
    const unit = words.length > 1 && last !== undefined && UNITS.has(last) ? last : null
    const named = (unit === null ? words : words.slice(0, -1)).map(
        word => WORDS[word] ?? word,
    )
    const [first = '', ...rest] = named
    const text = [first.charAt(0).toUpperCase() + first.slice(1), ...rest].join(' ')
    return unit === null ? text : `${text} (${WORDS[unit] ?? unit})`
}

/** Returns the label of a table, by its dotted key and its own key `name`. */
export function sectionLabel(key: string, name: string): string {
    return SECTIONS[key] ?? settingLabel(name)
}
