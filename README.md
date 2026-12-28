# Presentation Studio

An original Streamlit authoring workspace for student presentations and research posters. Built to complement Report Studio. It uses a custom, dependency-free browser editor, a Python/Streamlit server, and a persistent PostgreSQL database (such as Neon).

## Community Cloud deployment

1. Create a **new** private GitHub repository (or a repository with institutional approval). Upload the contents of this folder to the repository root, including the hidden `.streamlit` folder. Do not commit a real secrets file. The app entry point is `app.py`.
2. In Neon, create a database/branch and copy its connection string. This app uses its own `ps_*` tables and creates them on first launch; it does not alter Report Studio's tables. Prefer a separate database and restricted database role with permission to create/use these tables.
3. Create a new app in Streamlit Community Cloud from the repository and select `app.py`. Note its final public URL.
4. In the app's **Secrets** settings, add the following TOML (replace the three example values):

```toml
DATABASE_URL = "postgresql://USER:PASSWORD@YOUR-NEON-HOST/DB?sslmode=require"
INSTRUCTOR_PASSWORD = "replace-with-a-long-random-password"
PUBLIC_BASE_URL = "https://your-presentation-studio.streamlit.app"
LOCAL_DEMO = false
```

Use the actual deployed HTTPS URL in `PUBLIC_BASE_URL`, with no query string. The value is embedded in QR codes at submission time, so keep the app address stable. Do not use the connection string or credentials in a public repository. The app requires a password of at least 16 characters in production. It fails closed when configuration is missing instead of silently switching to a local database.

## Local testing

Python 3.11+ is recommended. From the project folder:

```bash
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Create `.streamlit/secrets.toml` with:

```toml
LOCAL_DEMO = true
INSTRUCTOR_PASSWORD = "demo-instructor-only"
PUBLIC_BASE_URL = "http://localhost:8501"
```

Then run `streamlit run app.py`. This explicit local-only mode uses a SQLite file in the project folder. Codes and projects persist between local restarts. Do not enable this mode on Community Cloud. A localhost QR link will not work on another device.

## Workflow

### Instructor

1. Sign in with the instructor password.
2. Under **Student access**, create a display name and course/section for each student; give each student their randomly generated private access code. The code is only shown after creation/reset; the database stores its hash. Students should not share codes.
3. Filter projects by course and status, inspect drafts/submissions, saved versions, counts and activity records.
4. Download the exact certified PDF. The instructor may also prepare an editable `.pptx` derivative; this file is explicitly labeled **not a certified PDF**.
5. A reset code invalidates the old code for subsequent sign-ins but does not force existing sessions to end.

### Student

1. Sign in using the personal access code.
2. Create a project: widescreen or standard slides, a landscape/portrait 48 × 36 / 36 × 48 in research poster, or a 36 × 24 in poster. Choose Blank or Research layout.
3. Insert text boxes, rectangles, circles, line shapes and images (PNG/JPEG). Write directly in the inspector, drag elements, resize using the corner handle, set colors and text alignment, change backgrounds and reorder layers. Slides can be added, duplicated, moved and deleted; a poster is one page.
4. Use Undo/Redo and Present to rehearse. Click Save before leaving the workspace; drafts also auto-save after changes. The design reserves a footer for certification; keep content above it.
5. Click **Review & submit**. The server saves the latest canvas and renders a draft PDF. Inspect all pages in the preview (or download the draft). Fonts and wrapping can differ a little from the live canvas; the PDF preview is authoritative.
6. Confirm and submit. The app locks that project and stores the exact certified PDF, canonical editable document, version and certification metadata. The official PDF has a QR code on each page and may be downloaded by its owner and instructor.

### Verification

Scan the QR code with a phone or use the link in the app. It opens a public metadata page containing the student display name, project title, course, submission time, saved version, identifier and SHA-256 fingerprint. The public page does **not** expose the PDF or the edit history.

To verify the exact digital submission, upload the PDF at the verification page. Its hash must match the stored hash. The verification page does not store that upload. Any modification, including some metadata changes or re-saving the PDF, causes a mismatch. A printed poster's QR code verifies that a record exists, not that the print is an exact reproduction. Use the original certified PDF to compare visually if necessary.

## Academic integrity and privacy boundaries

- Standard copy, cut, paste, keyboard shortcuts and text dropping are blocked inside the browser editor. Ordinary images may be uploaded intentionally from files. This restriction is not a secure examination environment: browser developer tools, assistive input mechanisms, screenshots, OCR, manual transcription, images and other devices can bypass it. Do not treat clipboard restrictions or counts as proof of authorship.
- The server logs timestamped save events, counts of elements/text/images and client-reported clipboard blocking attempts. It does not record raw keystrokes. Snapshot counts are not actual typing speed, time on task, or an AI detector.
- Submissions are immutable **through the app**; database administrators retain control over the database. There is no cryptographic digital-signature authority. QR verification checks the app's record and optionally the exact file bytes. It does not independently authenticate the person who used an access code.
- The QR page is reachable by anyone with the unguessable link. The student is warned before submitting that display name, course, title, and timestamp become visible via that link. Consider using institutional IDs or pseudonyms instead of full student names and review FERPA/institutional privacy requirements before deployment. Do not upload private or regulated data to an unapproved installation.
- This version uses simple code authentication, not institutional SSO or roles beyond instructor/student. For campus production, consider SSO, server-side rate limiting, account revocation, encrypted backups and retention policies.
- The editor supports up to 30 slides, 150 elements per page and a 16 MB serialized document. It supports text boxes, shapes and images; complex native tables, charts, animations, video, speaker notes and collaborative co-editing are not yet implemented. The verified artifact is a static PDF. The editable PPTX derivative is instructor-only and does not have an authenticity guarantee.
- No external APIs or AI subscriptions are needed.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover every physical page preset, access-code isolation, reset, optimistic draft version checks, final submission locks, verified PDF fingerprints, embedded QR URL, and editable PPTX construction. PostgreSQL connection requires your actual Neon database; local tests use SQLite. Also complete a browser acceptance test after deployment: create student, open editor, type, attempt to paste, upload a PNG, add a slide, save, review, certify, scan QR on another device, and upload the downloaded PDF; a modified copy should fail.
