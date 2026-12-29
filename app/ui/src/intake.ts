// Files the physician adds at once (R2.1, D-46): how many are taken, and what the screen says.

/** Files taken at once; each is read into memory and checked one after another. */
export const MAX_FILES = 50;

/**
 * Splits what was dropped or chosen into the files taken now and the number left out.
 *
 * Args:
 *   files: The files, in the order they came.
 *   limit: How many are taken at once.
 *
 * Returns:
 *   The files to add, and how many were not.
 */
export function takeFiles<T>(files: readonly T[], limit: number = MAX_FILES): { taken: T[]; left: number } {
  return { taken: files.slice(0, limit), left: Math.max(0, files.length - limit) };
}

/**
 * Whether a file can be read now. One that is kept in iCloud or OneDrive while the computer is offline, was moved after it was
 * chosen, or lies on a stick that was taken out cannot, and sending it fails just as when the app has stopped.
 *
 * Args:
 *   file: The file; its first byte is read, which also fetches it from the cloud.
 */
export async function canBeRead(file: Blob): Promise<boolean> {
  try {
    await file.slice(0, 1).arrayBuffer();
    return true;
  } catch {
    return false;
  }
}
