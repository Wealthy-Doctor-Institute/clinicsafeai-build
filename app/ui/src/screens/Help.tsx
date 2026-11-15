/** R8.1: how the check works, in plain language. No compliance claims (invariant 8). */
export function Help() {
  return (
    <div className="page help">
      <h1>How ClinicSafeAI checks a file</h1>
      <p>
        ClinicSafeAI runs only on this computer. The file, the original names and the codes never leave it. The
        only thing that leaves is the version you approve and download or copy.
      </p>
      <h2>What is replaced</h2>
      <p>
        The check follows the HIPAA Safe Harbor list of 18 kinds of identifying information, for the patient and for
        relatives, employers and household members:
      </p>
      <ul>
        <li>Names, street addresses, cities and other places smaller than a state, phone and fax numbers, email and web
          addresses, record, account, plan, licence, vehicle and device numbers: replaced with a code such as
          [PATIENT-7K3Q9F]. The same name gets the same code every time.</li>
        <li>Dates: only the year is kept.</li>
        <li>Ages over 89: shown as 90+, and the year is withheld.</li>
        <li>ZIP codes: only the first three digits are kept, or 000 for small areas.</li>
      </ul>
      <h2>Your part</h2>
      <ul>
        <li>Items marked <strong>Needs your check</strong> are hidden until you choose Remove or Keep.</li>
        <li>Select any text the check missed and choose its type to replace it.</li>
        <li>Approve only when you know of no remaining information that could identify the patient. Approval is
          recorded with the time, without any patient details.</li>
      </ul>
      <h2>Limits</h2>
      <ul>
        <li>The check is automatic and can miss things, especially unusual spellings and details written in free
          text, such as a rare job or a small town. Your review is what makes the result a Safe Harbor candidate.</li>
        <li>Scanned pages, pictures and embedded objects can't be checked yet; files that contain them can't be
          shared.</li>
        <li>Use only your practice's AI service covered by a Business Associate Agreement, never a personal account.</li>
      </ul>
      <h2>Restore names</h2>
      <p>
        Paste the AI answer into Restore names and enter your PIN. The codes are replaced with the stored details,
        which are kept encrypted on this computer.
      </p>
    </div>
  );
}
