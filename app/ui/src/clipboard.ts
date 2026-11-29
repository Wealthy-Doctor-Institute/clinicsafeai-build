// Copying text for the physician. A browser tab offers navigator.clipboard; the web view of the
// desktop window does not on every system, so the older copy command is the fallback. Resolves
// false when neither works, so the screen can say so instead of reporting a copy that did not happen.

type Clip = { clipboard?: { writeText?: (text: string) => Promise<void> } };
type Doc = Pick<Document, "createElement" | "execCommand"> & { body: Pick<HTMLElement, "appendChild"> };

export async function copyText(text: string, nav: Clip | undefined = globalThis.navigator,
                               doc: Doc | undefined = globalThis.document): Promise<boolean> {
  try {
    if (nav?.clipboard && typeof nav.clipboard.writeText === "function") {
      await nav.clipboard.writeText(text);
      return true;
    }
  } catch {
    // not allowed here: try the older command
  }
  if (!doc) return false;
  let area: HTMLTextAreaElement | null = null;
  try {
    area = doc.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.left = "-9999px";
    area.style.opacity = "0";
    doc.body.appendChild(area);
    area.select();
    return doc.execCommand("copy");
  } catch {
    return false;
  } finally {
    area?.remove();              // the text does not stay in the page
  }
}
