/** The ClinicSafeAI mark: a shield with a check, the same drawing as the app icon (app/launcher/assets). */
export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg className="mark" width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <rect x="2" y="2" width="60" height="60" rx="14" fill="var(--pine)" />
      <path d="M17 17.5 32 15l15 2.5v16L32 52 17 33.5z" fill="#fff" />
      <path d="M24.5 33 30 38.5 40.5 27" fill="none" stroke="var(--pine)" strokeWidth="4.2" strokeLinecap="round"
        strokeLinejoin="round" />
    </svg>
  );
}

export function Brand() {
  return (
    <span className="brandmark">
      <Mark />
      <span className="wordmark">ClinicSafeAI</span>
    </span>
  );
}
