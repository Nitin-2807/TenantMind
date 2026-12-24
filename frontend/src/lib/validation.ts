/**
 * Client-side mirrors of the backend's field rules (UX only — the backend
 * re-validates and stays authoritative). Each validator returns a friendly
 * message, or `null` when the value is acceptable.
 */

export type FieldError = string | null;

export const VALIDATION = {
  /** `app.schemas.fields.TENANT_SLUG_PATTERN`. */
  slugPattern: /^[a-z0-9]+(?:-[a-z0-9]+)*$/,
  slugMax: 100,
  tenantNameMax: 255,
  emailMax: 320,
  /** `app.schemas.fields.EMAIL_PATTERN`. */
  emailPattern:
    /^[^\s@,;:<>()[\]\\"]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,63}$/,
  newPasswordMin: 12,
  passwordMax: 128,
  questionMax: 500,
  uploadMaxBytes: 10 * 1024 * 1024,
  filenameMax: 255,
  allowedUploadExtensions: [".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".html"],
} as const;

export function validateSlug(value: string): FieldError {
  const slug = value.trim().toLowerCase();
  if (!slug) return "Slug is required.";
  if (slug.length > VALIDATION.slugMax) return `Keep the slug under ${VALIDATION.slugMax} characters.`;
  if (!VALIDATION.slugPattern.test(slug)) {
    return "Use lowercase letters, numbers, and dashes (e.g. acme-corp).";
  }
  return null;
}

export function validateTenantName(value: string): FieldError {
  const name = value.trim();
  if (!name) return "Organization name is required.";
  if (name.length > VALIDATION.tenantNameMax) {
    return `Keep the name under ${VALIDATION.tenantNameMax} characters.`;
  }
  return null;
}

export function validateEmail(value: string): FieldError {
  const email = value.trim();
  if (!email) return "Email is required.";
  if (email.length > VALIDATION.emailMax || !VALIDATION.emailPattern.test(email)) {
    return "Enter a valid email address.";
  }
  return null;
}

/** Sign-in: any non-empty password (the backend decides if it is right). */
export function validateLoginPassword(value: string): FieldError {
  if (!value) return "Password is required.";
  if (value.length > VALIDATION.passwordMax) return "That password is too long.";
  return null;
}

/** New passwords (registration, invites): 12–128 characters. */
export function validateNewPassword(value: string): FieldError {
  if (!value) return "Password is required.";
  if (value.length < VALIDATION.newPasswordMin) {
    return `Password must be at least ${VALIDATION.newPasswordMin} characters.`;
  }
  if (value.length > VALIDATION.passwordMax) {
    return `Password must be at most ${VALIDATION.passwordMax} characters.`;
  }
  return null;
}

export function validateQuestion(value: string): FieldError {
  const question = value.trim();
  if (!question) return "Type a question first.";
  if (question.length > VALIDATION.questionMax) {
    return `Keep your question under ${VALIDATION.questionMax} characters.`;
  }
  return null;
}

/** Characters the backend refuses in a filename (control/format/bidi). */
const FORBIDDEN_FILENAME_CHARACTERS = /[\u0000-\u001f\u007f-\u009f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]/;

function extensionOf(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot > 0 ? filename.slice(dot).toLowerCase() : "";
}

export function validateUploadFile(file: File): FieldError {
  const name = file.name.trim();
  if (!name) return "Choose a file with a name.";
  if (name.startsWith(".")) return "Choose a file whose name does not begin with a dot.";
  if (name.includes("/") || name.includes("\\")) return "Choose a file whose name has no folder path.";
  if (FORBIDDEN_FILENAME_CHARACTERS.test(name)) {
    return "Rename the file: its name contains characters that are not allowed.";
  }
  if (name.length > VALIDATION.filenameMax) {
    return `Rename the file to under ${VALIDATION.filenameMax} characters.`;
  }
  const extension = extensionOf(name);
  if (!(VALIDATION.allowedUploadExtensions as readonly string[]).includes(extension)) {
    return `That file type isn't supported. Use ${VALIDATION.allowedUploadExtensions.join(", ")}.`;
  }
  if (file.size === 0) return "That file is empty.";
  if (file.size > VALIDATION.uploadMaxBytes) {
    return `That file exceeds the ${VALIDATION.uploadMaxBytes / (1024 * 1024)} MB upload limit.`;
  }
  return null;
}
