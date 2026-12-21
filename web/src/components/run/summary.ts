import type { SummaryView } from '../../api/generated/types.gen'

/** Returns the sentence that counts a finished run's imports. */
export function importedSentence(summary: SummaryView): string {
    const count =
        summary.imported === 1 ? '1 release' : `${String(summary.imported)} releases`
    const imported = summary.imported === 0 ? 'Imported no releases' : `Imported ${count}`
    return summary.interrupted ? `${imported}; the run was stopped.` : `${imported}.`
}

/** Returns the sentence of a release that a run skipped, from its "folder: reason" line. */
export function skippedSentence(line: string): string {
    return sentence(`Skipped ${line}`)
}

/** Returns the sentence of a release whose import failed, from its "folder: error" line. */
export function failedSentence(line: string): string {
    return sentence(`Failed to import ${line}`)
}

function sentence(text: string): string {
    return /[!.?]$/.test(text) ? text : `${text}.`
}
