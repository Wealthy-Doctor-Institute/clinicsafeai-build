// Saving a file through the desktop window (app/launcher/native.py, Bridge.save_file).
//
// The window library returns a call's value by running eval() in this page. This screen is served
// with a content security policy that forbids eval (script-src 'self'), so in the real window that
// promise never settles. Each save therefore carries a ticket, and the window answers with an
// event that names the ticket. Whichever arrives first, the event or the promise, is the answer.

export const SAVED_EVENT = "clinicsafeai-saved";

export interface SaveAnswer {
  saved: boolean;
  error?: string;
}

export interface WindowBridge {
  save_file: (name: string, base64: string, ticket: string) => Promise<SaveAnswer | undefined> | undefined;
}

let saves = 0;

export function saveThroughWindow(bridge: WindowBridge, name: string, base64: string,
                                  target: EventTarget = window): Promise<SaveAnswer> {
  const ticket = `save-${Date.now().toString(36)}-${++saves}`;
  return new Promise((resolve) => {
    const settle = (answer: SaveAnswer) => {
      target.removeEventListener(SAVED_EVENT, heard);
      resolve(answer.error ? { saved: answer.saved, error: answer.error } : { saved: answer.saved });
    };
    function heard(event: Event) {
      const detail = (event as CustomEvent<SaveAnswer & { ticket?: string }>).detail;
      if (detail && detail.ticket === ticket) settle(detail);
    }
    target.addEventListener(SAVED_EVENT, heard);
    try {
      Promise.resolve(bridge.save_file(name, base64, ticket)).then(
        (answer) => { if (answer && typeof answer.saved === "boolean") settle(answer); },
        () => settle({ saved: false, error: "bridge_failed" }),
      );
    } catch {
      settle({ saved: false, error: "bridge_failed" });
    }
  });
}
