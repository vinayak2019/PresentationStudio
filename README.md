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
2. Under **Class enrollment**, create one course/section enrollment code and share it with that entire class. Students register themselves. Copy the code when it is generated, because only its hash is stored. Close enrollment after registration, or rotate a leaked code.
3. Filter projects by course and status, inspect drafts/submissions, saved versions, counts and activity records.
4. Download the exact certified PDF. The instructor may also prepare an editable `.pptx` derivative; this file is explicitly labeled **not a certified PDF**.
5. If a student forgets a password, confirm their identity and issue a one-time reset code in the roster. Resetting a password invalidates existing student sessions. Disable an individual course enrollment if needed.

### Student

1. Choose **Create account** and enter your name, email, the class enrollment code and a private password (12–128 characters). Sign in subsequently with email and password only. Use **Join another course** for additional sections.
2. Create a project: widescreen or standard slides, a landscape/portrait 48 × 36 / 36 × 48 in research poster, or a 36 × 24 in poster. Choose Blank or Research layout.
3. Insert text boxes, rectangles, circles, line shapes and images (PNG/JPEG). Click directly in a text box or shape to type, drag its selection border to move, resize using the eight handles, and format from the ribbon. Slides can be added, duplicated, moved and deleted; a poster is one page.
4. Use Undo/Redo and Present to rehearse. Click Save before leaving the workspace; drafts also auto-save after changes. The design reserves a footer for certification; keep content above it.
5. Click **Review & submit**. The server saves the latest canvas and renders a draft PDF. Inspect all pages in the preview. Fonts and wrapping can differ a little from the live canvas; the PDF preview is authoritative.
6. Confirm and submit. The app locks that project and stores the exact certified PDF, canonical editable document, version and certification metadata. The official PDF has a QR code on each page and may be downloaded by its owner and instructor.

### Verification

Scan the QR code with a phone or use the link in the app. It opens a public metadata page containing the student display name, project title, course, submission time, saved version, identifier and SHA-256 fingerprint. The public page does **not** expose the PDF or the edit history.

To verify the exact digital submission, upload the PDF at the verification page. Its hash must match the stored hash. The verification page does not store that upload. Any modification, including some metadata changes or re-saving the PDF, causes a mismatch. A printed poster's QR code verifies that a record exists, not that the print is an exact reproduction. Use the original certified PDF to compare visually if necessary.

## Academic integrity and privacy boundaries

- Standard copy, cut, paste, keyboard shortcuts and text dropping are blocked inside the browser editor. Ordinary images may be uploaded intentionally from files. This restriction is not a secure examination environment: browser developer tools, assistive input mechanisms, screenshots, OCR, manual transcription, images and other devices can bypass it. Do not treat clipboard restrictions or counts as proof of authorship.
- The server logs timestamped save events, counts of elements/text/images and client-reported clipboard blocking attempts. It does not record raw keystrokes. Snapshot counts are not actual typing speed, time on task, or an AI detector.
- Submissions are immutable **through the app**; database administrators retain control over the database. There is no cryptographic digital-signature authority. QR verification checks the app's record and optionally the exact file bytes. It does not independently authenticate the person who registered or signed in.
- The QR page is reachable by anyone with the unguessable link. The student is warned before submitting that display name, course, title, and timestamp become visible via that link. Consider using institutional IDs or pseudonyms instead of full student names and review FERPA/institutional privacy requirements before deployment. Do not upload private or regulated data to an unapproved installation.
- Student accounts use email and salted password hashes; enrollment codes are shared invitations, not login credentials. Email addresses are self-reported and not verified. Instructor and student are the only roles. For campus production, consider institutional SSO, verified enrollment, network-level rate limiting, encrypted backups and retention policies.
- The editor supports up to 30 slides, 150 elements per page and a 16 MB serialized document. It supports text boxes, shapes, images, data-based tables and charts, and chemical drawings; animations, video, speaker notes and collaborative co-editing are not yet implemented. The verified artifact is a static PDF. The editable PPTX derivative is instructor-only and does not have an authenticity guarantee.
- No external APIs or AI subscriptions are needed.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover every physical page preset, account and course isolation, password reset, optimistic draft version checks, final submission locks, verified PDF fingerprints, embedded QR URL, and editable PPTX construction. PostgreSQL connection requires your actual Neon database; local tests use SQLite. Also complete a browser acceptance test after deployment: create a class code, register a student, open editor, type, attempt to paste, upload a PNG, add a slide, save, review, certify, scan QR on another device, and upload the downloaded PDF; a modified copy should fail.

## Version 2 — integrity controls and scientific figures

### Updating an existing deployment
Replace the application files with this release, including the **new `packages.txt`**, and reboot the Streamlit Community Cloud app so its dependency/install step runs. Community Cloud installs the Debian Tesseract executable and English language pack from that file; the Python packages include RDKit, matplotlib and openpyxl. If you run locally, install the system Tesseract executable (with English OCR data) and ensure it is on PATH, in addition to installing the Python requirements. OCR uses the local executable, not an account/API or generative AI. If OCR is enabled but fails or exceeds its processing budget, the document requires human approval; failure never silently passes.

Reuse the existing DATABASE_URL, instructor password and deployed URL. The release automatically creates four additional `ps_*` tables for assignments, assignment links, review requests, and frozen integrity reports. No existing rows or previous certified PDFs are rewritten. Existing drafts without an assignment use General project rules; previously certified records remain verifiable and are labeled as legacy, without claiming they passed the new checks. Back up the database before deploying. No production Neon connection has been used for testing.

### Instructor: Assignment rules
Under **Assignment rules**, edit General project or create course-specific assignments. A blank course means any course. The course string must match the student's course exactly. When an instructor-created assignment applies to a student, new projects must choose an applicable assignment instead of the General fallback. Existing projects retain their assignment. Changing policy settings applies to linked drafts, invalidates approvals tied to different rule contents, and does not change submitted records.

Default policy (configurable, not universal or evidentiary thresholds):

| Rule | Default |
|---|---|
| Maximum individual external-image bounding-box coverage per page | 45% |
| Maximum combined union coverage of external-image bounding boxes | 55% |
| Max external images per project | 30 |
| Readable native words per slide | 6 |
| Readable native words per poster | 60 |
| Flag native word share below | 50% estimated native/(native + OCR words) |
| Flag OCR words in one external image | 45 (additional character/line heuristics also apply) |
| Flag total OCR words across a page | 75 |
| Image source type + details and figure captions | Required |
| OCR screening and instructor approval of flagged content | Enabled |

Coverage is measured on the useful design area (verification footer excluded). All external-image bounding boxes are considered, including images behind other objects; overlapping boxes use union area. The editor does not allow image backgrounds. Native word counts approximate readable PDF lines, exclude tiny/low-contrast/obscured/duplicate/template-placeholder text, and do not include captions or text embedded in data figures. These estimates may undercount legitimate content or overcount cleverly manipulated content; title or figure-only slides may need a lower minimum. Scientific figures built from validated data/SMILES are not counted as external images. Required source details are self-reported rather than independently validated.

### Instructor: review queue
Oversized/combined image coverage, missing required provenance/caption, and insufficient readable native text **block** certification and cannot be overridden by approving a flag. Text-heavy OCR results, low native share, declared AI-assisted sources, OCR failure, and page-level OCR text accumulation are flags. When review is required, the student can request it only after resolving the hard blocking rules. The instructor can inspect the actual saved draft, image previews, captions, sources and screening metrics, then approve or request revision with a note. The approval applies only to the exact document content hash and exact policy hash; modifications require a new review unless restored to those exact inputs. Rejected requests require changed content or policy before resubmission. Stale requests are marked when opened; they cannot be approved. Server submission re-evaluates the saved document and checks current rule/approval hashes while atomically creating the PDF and permanent record.

### Student: scientific figure builder
Use **Insert → Data / molecule** in the canvas. The latest draft is saved before entering the builder. Choose one of:
- Table from manual CSV-formatted data or an uploaded CSV/XLSX (first worksheet; up to 8 columns, 12 data rows plus header per table; excess rows/columns are explicitly indicated and truncated).
- Scatter, line, or bar plot from numeric values; choose X/Y columns and axis labels. Up to 1,000 points or 30 bars. CSV/XLSX files are limited to 2 MB, 1,000 data rows, 16 columns and short cell values.
- RDKit-generated structure from SMILES, or reaction scheme from reaction SMILES (e.g., `CC=O>>CCO`; depiction only, not validation of reaction chemistry). Molecules/reactions are not reconstructed from arbitrary uploaded images.

Type a caption and specific source. Select an existing scientific figure then **Edit data / structure** to update its source data; otherwise insert a new figure. All data/SMILES is stored as validated structured content. Server-generated previews are ignored if a client tries to replace them, and the PDF renderer regenerates figures from source values. Charts and tables are rendered at high resolution in the official PDF; the instructor's PPTX derivative uses editable chart/table objects. Chemical drawings are picture objects in the PPTX derivative. Images uploaded normally are instead screened as external images. Data imports are deliberately allowed, and paste is disabled in the canvas but not in Streamlit data entry controls (data builder content is bounded and does not count as native narrative text).

The review PDF is preview-only for students. A student can download only the certified PDF after checks and any required review. Instructor draft downloads are labeled uncertified. Screenshots and other client-side capture or transcription cannot be prevented.

### Verification and interpretation
The public QR page checks the exact PDF fingerprint and now states whether an integrity record existed and passed the applicable rules at certification. It shows assignment and whether flagged content was approved / OCR was enabled, not individual flags, image sources or internal review notes. The private instructor report includes the exact saved rules, screening status, review note and per-page estimates. The report remains unchanged if assignment rules change later.

The screening detects layout and text features, **not AI provenance**. Legitimate scientific figures may be flagged and AI-assisted ones may go unflagged; use human review and course disclosure policies rather than automatic misconduct judgments. English OCR can miss non-English text and stylized text. Clipboard controls and save counts remain indicators, not proof of authorship. Students can still manually transcribe or work outside the system, and no software can prevent a screenshot.

### Verification tests
Run `python -m unittest discover -s tests -v` from the app directory after installing dependencies and Tesseract. Version 2 includes tests of oversize/tiled-image blocking, invisible native text, source/caption rules, actual OCR on a text-heavy image, legitimate image screening, OCR failure, assignment visibility, exact-content and policy-bound review, immutable certification records, CSV/Excel, RDKit, and PDF/PPTX export. Streamlit AppTest exercised login, the scientific builder, review/certification, instructor approval, and public verification with SQLite. See the version 3 notes for the local browser tests; live Neon/Community Cloud deployment remains to be tested.

## Version 3 — direct-edit canvas and ribbon

The editor now uses a two-column workspace: slide thumbnails and a broad editing canvas. There is no right-hand inspector.

- **Click and type:** create a text box from Home or Insert, or click the interior of an existing text box or filled shape, and type directly on the page. Text is stored as native editable content. Text boxes can grow vertically as you type; turn off Home → Auto-grow or resize vertically to use a fixed height. An overflow marker warns when fixed-height text is outside the available box. Lines are graphical objects rather than text containers.
- **Home:** font family, size, bold, italic, underline, text and fill colors, outline settings, horizontal/vertical alignment, bullets, duplicate/delete. Formatting applies to the whole selected text box or shape, not mixed character-level formatting within a single box. Use separate text boxes for different fonts or styles.
- **Insert:** text boxes, rectangles, ellipses, lines, external images, data/chemical figure builder.
- **Design:** page background and physical page size. **Arrange:** numeric position/size, centering and object layers.
- **Figure:** select a figure/image to edit its caption, source and provenance from the ribbon, or reopen the scientific figure builder; the most recently edited slide is restored when returning to the canvas.
- Use a selected object's **border to move** it, and use any of eight handles to resize it. Click within a text box/shape for ordinary text selection and caret navigation. Escape exits typing; after leaving a text field, arrow keys nudge the object and Shift+arrow moves it farther. Ctrl/Command+Z/Y undo/redo; Ctrl/Command+B/I/U format text; Ctrl/Command+S saves. The Copy/Cut/Paste policy remains blocked in the editor. The bottom zoom controls independently allow Fit, zoom out and zoom in.
- Saving, leaving for Projects, signing out, opening the figure builder, or requesting Review & submit flushes the current draft first. The auto-save acknowledgement does not replace the current text input, preserving the caret. The PDF preview is still authoritative before final submission.
- Text in shapes now counts as readable native content only when it satisfies the same size, contrast, visibility and clipping checks. Shape text and formatting persist in both certified PDF and editable PPTX exports. For consistent font measurements, unmodified Liberation Sans, Serif and Mono (SIL Open Font License; see `studio/editor/fonts/LICENSE.txt`) are bundled and used in the canvas/PDF. The editable PowerPoint copy references their metric-compatible Arial, Times New Roman and Courier New equivalents; final appearance can vary if those are not installed. Plain-text wrapping and very long words can still vary slightly across renderers, so inspect the review PDF.
- Database configuration and academic-integrity settings are unchanged. Existing certified PDFs remain immutable.

Validation: the Python test suite includes shape text, readable native-word checks, sanitization of formatting, PDF/PPTX round trips, and older document compatibility. Local Chromium browser testing exercised typing inside text boxes and shapes, continued typing after auto-save, font formatting, growth/resize/move, clipboard blocking, and certification. The resulting PDF was checked to include the complete test text. Live Neon/Community Cloud deployment is not performed by this package.

## Version 4 — full-screen editing

Click **Full screen** in the editor command bar to expand the working area while keeping the ribbon, slide navigator, direct editing, and zoom controls. Click **Exit full screen** or press Esc to return to the normal app. This is separate from **Present**, the read-only slideshow. You can also start and exit the slideshow while editing in full screen. The canvas automatically refits when Fit zoom is active; manual zoom is preserved. Full-screen mode does not change the project, save status, or integrity rules. Navigating to the scientific builder, review, or projects exits this view as the draft is saved.

The browser Fullscreen API is used when permitted; in embedded situations with a same-origin Streamlit iframe, the editor can instead maximize within the browser window. Browser controls remain visible in this fallback. If both are blocked by the browser/embedding policy, the editor reports that full screen is unavailable. No database migration or new dependencies are needed.

Validation: all 14 existing Python tests passed. Local Chromium tests exercised both the Fullscreen API and same-origin iframe fallback, including editing, formatting, navigating slides, toggling presentation mode, leaving full screen, and saving. A local Streamlit demo test also passed full-screen editing, autosave, exit and Review & submit.

## Version 5 — self-registration and shared class enrollment

**Instructor:** Open **Class enrollment**, enter a unique course/section label, and generate a single shared code. Copy it and distribute it to the class. The roster populates automatically. Close registration when finished; if a code leaks, rotate it (the new code retains the open/closed setting). Neither closing nor rotating the code prevents already registered students from signing in. The code is reusable by the class during registration only, never as a personal sign-in credential.

**Student:** Create an account once with name, email, password and the class code. Subsequent sign-ins require only email and password. One account can join more courses via **Join another course**; switch among active course workspaces. The instructor's assignment rules use the same generated course labels.

Password recovery: the instructor privately issues a one-time reset code to an identified student. It expires after 24 hours; the student enters it on the **Reset password** tab and chooses a new password. Password resets revoke prior signed-in sessions on their next server interaction. The instructor can disable individual enrollments. Passwords are salted PBKDF2-SHA256 hashes, and invitations/reset codes are hashed. Eight unsuccessful attempts against a registered email temporarily lock that account for two minutes. This is a modest account-level control, not comprehensive abuse protection. Email ownership is not verified; use institutional SSO for stronger identity assurance. No email service is needed.

**Deployment:** reuse the existing Neon URL, instructor password and public base URL. The app creates three new ps_ tables automatically (accounts, course invites and enrollments); no new secrets or libraries are required. The old personal access-code login and manual creation screens have been removed. For this testing release, legacy test students/projects are not migrated and are excluded from the new roster, project list and review queue. No tables or previous certified records are deleted automatically, and Report Studio tables are unaffected. Existing QR records still resolve if the stored records remain; use a fresh Presentation Studio database/branch if you need an entirely empty test environment.

Validation: 18 automated tests passed, including shared-code registration, course ownership, login throttling, disabled enrollments, code rotation/closure and single-use password recovery. Local Streamlit AppTest exercised instructor code creation, two student registrations, returning email/password login, project creation and isolation, and closing enrollment. Live Neon/Community Cloud deployment has not been tested.
