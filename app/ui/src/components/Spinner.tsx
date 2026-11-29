/** A small turning ring shown while ClinicSafeAI works (decorative: the words next to it say what). */
export function Spinner() {
  return <span className="spinner" aria-hidden="true" />;
}

/** A line that says what is happening, with the spinner (role=status, read out by screen readers). */
export function Working({ children }: { children: React.ReactNode }) {
  return (
    <div className="working" role="status">
      <Spinner />
      <span>{children}</span>
    </div>
  );
}
