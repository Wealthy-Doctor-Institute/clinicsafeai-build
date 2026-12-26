import type { KeyboardEvent } from "react";

import { Icon } from "../../components/Icon.tsx";
import { ADDABLE, categoryLabel, family, HIDE, reviewWording, SHOW } from "../../labels.ts";
import { type Item, RETYPABLE, staysVisible } from "./model.ts";

export interface ItemActions {
  busy: boolean;
  reviewing: boolean;
  onDecide: (action: "remove" | "keep") => void;
  onRetype: (category: string) => void;
  onTakeBack: () => void;
}

/** What a decision covers: every open place of the value, and later files (contract 0.12.0, D-53). */
export interface Reach {
  places: Item[];
  allPlaces: boolean;
  onAllPlaces: (on: boolean) => void;
  remember: boolean;
  onRemember: (on: boolean) => void;
  onPick: (id: string) => void;
}

/** A held Enter key repeats: on the two choices for a word it must not decide one item after another. */
const noRepeat = (e: KeyboardEvent) => {
  if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault();
};

/** The item's type: a menu while it can be changed, its name otherwise. */
function TypeMenu({ item, busy, reviewing, onRetype }: ItemActions & { item: Item }) {
  const dot = <span className={`dot f-${family(item.category)}`} />;
  if (item.category === "WORDING" || !reviewing || !RETYPABLE.includes(item.status)) {
    return <p className="type">{dot}{categoryLabel(item.category)}</p>;
  }
  const choices = ADDABLE.includes(item.category) ? ADDABLE : [item.category, ...ADDABLE];
  return (
    <span className="type menu">
      {dot}
      <select aria-label="Type of this item" value={item.category} disabled={busy} onChange={(e) => onRetype(e.target.value)}>
        {choices.map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
      </select>
    </span>
  );
}

/** The two choices for a word (D-41); the one that holds is marked and not offered again. */
function Choices({ item, busy, onDecide }: ItemActions & { item: Item }) {
  const hidden = item.status === "auto" || item.status === "removed_by_user";
  const shown = item.status === "kept_by_user";
  return (
    <div className="choice" role="group" aria-label="In the version to share">
      <button className={hidden ? "chosen" : item.status === "review" ? "primary" : ""} aria-pressed={hidden} title="H"
        data-focus="hide" disabled={busy || hidden} onKeyDown={noRepeat} onClick={() => onDecide("remove")}>{HIDE}</button>
      <button className={shown ? "chosen" : ""} aria-pressed={shown} title="S"
        disabled={busy || shown} onKeyDown={noRepeat} onClick={() => onDecide("keep")}>{SHOW}</button>
    </div>
  );
}

/** An item that waits for a decision, opened in the list: its type, why it asks, the two choices and
 * how far the choice reaches. */
export function OpenItem({ item, reach, ...actions }: ItemActions & { item: Item; reach: Reach }) {
  const at = reach.places.findIndex((p) => p.finding_id === item.finding_id);
  const step = (by: number) => reach.onPick(reach.places[(at + by + reach.places.length) % reach.places.length].finding_id);
  return (
    <div className="open-item">
      <TypeMenu item={item} {...actions} />
      <p className="reason">{reviewWording(item)}</p>
      {actions.reviewing && (
        <>
          <Choices item={item} {...actions} />
          {reach.places.length > 1 && (
            <div className="reach">
              <label className="check">
                <input type="checkbox" checked={reach.allPlaces} disabled={actions.busy} onChange={(e) => reach.onAllPlaces(e.target.checked)} />
                All {reach.places.length} places
              </label>
              <span className="stepper" role="group" aria-label="Look at each place">
                <button className="quiet" aria-label="Previous place" onClick={() => step(-1)}><Icon name="left" /></button>
                <span className="figures">{at + 1}/{reach.places.length}</span>
                <button className="quiet" aria-label="Next place" onClick={() => step(1)}><Icon name="right" /></button>
              </span>
            </div>
          )}
          {(item.can_remember || item.ordinary_word) && (
            <label className="check">
              <input type="checkbox" checked={reach.remember} disabled={actions.busy} onChange={(e) => reach.onRemember(e.target.checked)} />
              {item.ordinary_word ? "Do the same in later files" : "Hide it in later files too"}
            </label>
          )}
        </>
      )}
    </div>
  );
}

/** An item picked in the document that does not wait for a decision: what it was, what is shared, and
 * the way to change that. */
export function SettledItem({ item, ...actions }: ItemActions & { item: Item }) {
  const visible = staysVisible(item);
  const shared = item.hidden ? <em>left out of the download</em>
    : item.category === "WORDING" && !item.replacement ? <em>left out</em>
      : item.status === "kept_by_user" || visible ? null
        : <strong>{item.replacement}</strong>;
  const decidable = ["auto", "removed_by_user", "kept_by_user"].includes(item.status);
  return (
    <section className="settled" tabIndex={-1} data-focus="item" aria-label="The item you picked">
      <TypeMenu item={item} {...actions} />
      <p className="becomes">
        <span className="quote">{item.original}</span>
        {shared && <><span className="arrow" aria-label="is shared as">→</span>{shared}</>}
      </p>
      {actions.reviewing && visible && !item.hidden && <p className="reason">Stays as written. Choose another type to hide it.</p>}
      {actions.reviewing && !visible && decidable && <Choices item={item} {...actions} />}
      {actions.reviewing && item.status === "added_by_user" && <button disabled={actions.busy} onClick={actions.onTakeBack}>Take back</button>}
    </section>
  );
}
