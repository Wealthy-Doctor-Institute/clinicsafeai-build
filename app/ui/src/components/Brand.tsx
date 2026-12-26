/** The ClinicSafeAI mark: a shield with a check, the same drawing as the app icon (app/launcher/assets);
 * `light` turns its two colours round, for a dark ground. */
export function Mark({ size = 28, light = false }: { size?: number; light?: boolean }) {
  const [ground, shield] = light ? ["#fff", "var(--pine)"] : ["var(--pine)", "#fff"];
  return (
    <svg className="mark" width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <rect x="2" y="2" width="60" height="60" rx="14" fill={ground} />
      <path d="M17 17.5 32 15l15 2.5v16L32 52 17 33.5z" fill={shield} />
      <path d="M24.5 33 30 38.5 40.5 27" fill="none" stroke={ground} strokeWidth="4.2" strokeLinecap="round"
        strokeLinejoin="round" />
    </svg>
  );
}

export function Brand({ light = false }: { light?: boolean }) {
  return (
    <span className="brandmark">
      <Mark light={light} />
      <span className="wordmark">ClinicSafeAI</span>
    </span>
  );
}
