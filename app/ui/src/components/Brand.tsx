/** The sign of ClinicSafeAI: the square brackets every code stands in, around the bar that covers the name. The
 * same drawing as the app's icon (app/launcher/assets/icon.svg), here on whole pixels and in the ink of its ground. */
export function Sign() {
  return (
    <svg className="sign" width="22" height="20" viewBox="0 0 22 20" aria-hidden="true" focusable="false" fill="currentColor">
      <path d="M0 0h6v3H3v14h3v3H0zM22 0h-6v3h3v14h-3v3h6zM6 7h10v6H6z" />
    </svg>
  );
}

export function Brand() {
  return (
    <span className="brandmark">
      <Sign />
      <span className="wordmark">ClinicSafeAI</span>
    </span>
  );
}
