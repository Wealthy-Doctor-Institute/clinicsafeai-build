// How the person likes things shown: the view of a sheet, its zoom, the narrow sidebar. Kept in the web
// view's own storage, which the app window empties when it closes (private mode, D-35). Never anything
// about a file.

const KEY = "clinicsafeai.view.";

/** The choice made last, or `otherwise` when there is none or it is no longer one of the choices. */
export function remembered<T extends string | number | boolean>(name: string, otherwise: T, valid: (value: unknown) => boolean = (v) => typeof v === typeof otherwise): T {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(KEY + name) ?? "null");
    return kept !== null && valid(kept) ? kept as T : otherwise;
  } catch {
    return otherwise;
  }
}

export function remember(name: string, value: string | number | boolean): void {
  try {
    localStorage.setItem(KEY + name, JSON.stringify(value));
  } catch { /* no storage: the choice holds until the file is closed */ }
}
