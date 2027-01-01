/** What the Restore names screen says about a file it wrote: codes that stayed in it, or that it had none. */
const PAGES = /\.(pdf|png|jpe?g|tiff?)$/i;

/** The warning beside "Saved as ...", or null when every code found was replaced. */
export function restoredNote(saved: { name: string; restored: number; unknown: number }, clinic: boolean): string | null {
  if (saved.unknown > 0) {
    const one = saved.unknown === 1;
    return `${one ? "1 code was" : `${saved.unknown} codes were`} not restored and ${one ? "stays as it is" : "stay as they are"}: `
      + `not made ${clinic ? "at this clinic" : "on this computer"}, not complete, not read clearly, or standing for different details in different files.`;
  }
  if (saved.restored > 0) return null;
  return PAGES.test(saved.name)
    ? "No codes could be read in this file, so no names were put back. Where a page shows only the type, for example [PATIENT], that name can't be restored."
    : "No codes were found in this file, so no names were put back.";
}
