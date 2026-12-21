const UNITS = ['kB', 'MB', 'GB', 'TB', 'PB', 'EB', 'ZB', 'YB']
const STEP = 1000

/** Returns a byte count in decimal units, as the CLI's rich.filesize.decimal does. */
export function byteSize(bytes: number): string {
    if (bytes === 1) {
        return '1 byte'
    }
    if (bytes < STEP) {
        return `${bytes.toLocaleString('en-US')} bytes`
    }
    let unit = STEP ** 2
    let index = 0
    while (index < UNITS.length - 1 && bytes >= unit) {
        unit *= STEP
        index += 1
    }
    return `${grouped(tenths((STEP * bytes) / unit))} ${UNITS[index] ?? ''}`
}

// Python's format rounds a float's exact value, as toFixed does, but rounds an exact
// tie to even where toFixed rounds it up. A value is an exact tie at one decimal only
// when it is an odd number of quarters, whose tenfold is exact.
function tenths(value: number): string {
    const quarters = value * 4
    if (!Number.isInteger(quarters) || quarters % 2 === 0) {
        return value.toFixed(1)
    }
    const lower = Math.floor(value * 10)
    return ((lower % 2 === 0 ? lower : lower + 1) / 10).toFixed(1)
}

// Returns a number's text with a comma between each group of three integer digits.
function grouped(text: string): string {
    const [whole = '', fraction = ''] = text.split('.')
    return `${Number(whole).toLocaleString('en-US')}.${fraction}`
}
