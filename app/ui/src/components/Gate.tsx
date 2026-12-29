import type { ReactNode } from "react";

import { Brand } from "./Brand.tsx";
import { SheetDemo } from "./SheetDemo.tsx";

/** The screens before the app opens: start-up messages on one sheet, and, with `demo`, set-up and
 * sign-in: the invented note on the desk (left) shows what ClinicSafeAI does, the form is on the right.
 * `where` says whose saved names the form opens. */
export function Gate({ children, demo = false, where = "On this computer only" }: {
  children: ReactNode; demo?: boolean; where?: string;
}) {
  return (
    <div className={`gate${demo ? " split" : ""}`}>
      {demo && <div className="gate-desk"><SheetDemo /></div>}
      <div className="gate-panel">
        <Brand />
        {children}
        {demo && <p className="local">{where}</p>}
      </div>
    </div>
  );
}
