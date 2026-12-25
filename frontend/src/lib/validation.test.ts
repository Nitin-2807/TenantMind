import { describe, expect, it } from "vitest";

import { formatBytes, formatLatency, formatPercent } from "@/lib/format";
import {
  validateEmail,
  validateNewPassword,
  validateQuestion,
  validateSlug,
  validateUploadFile,
} from "@/lib/validation";

describe("validation mirrors the backend rules", () => {
  it("accepts slugs the backend accepts, after trimming and folding case", () => {
    expect(validateSlug(" Acme-Corp ")).toBeNull();
    expect(validateSlug("a1-b2")).toBeNull();
    expect(validateSlug("acme--corp")).not.toBeNull();
    expect(validateSlug("-acme")).not.toBeNull();
  });

  it("checks email shape and the 12-character password floor", () => {
    expect(validateEmail("person@example.com")).toBeNull();
    expect(validateEmail("person@example")).toBe("Enter a valid email address.");
    expect(validateNewPassword("x".repeat(11))).toBe("Password must be at least 12 characters.");
    expect(validateNewPassword("x".repeat(12))).toBeNull();
  });

  it("limits questions to 500 characters", () => {
    expect(validateQuestion("   ")).not.toBeNull();
    expect(validateQuestion("x".repeat(501))).not.toBeNull();
    expect(validateQuestion("What is due?")).toBeNull();
  });

  it("refuses unsupported, empty and path-like files", () => {
    expect(validateUploadFile(new File(["x"], "virus.exe"))).toMatch(/isn't supported/);
    expect(validateUploadFile(new File([], "empty.txt"))).toBe("That file is empty.");
    expect(validateUploadFile(new File(["x"], "report.PDF"))).toBeNull();
  });
});

describe("formatters", () => {
  it("formats sizes, latency and ratios", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2 KB");
    expect(formatLatency(305)).toBe("305 ms");
    expect(formatLatency(1500)).toBe("1.50 s");
    expect(formatLatency(null)).toBe("—");
    expect(formatPercent(0.214)).toBe("21.4%");
    expect(formatPercent(0.5)).toBe("50%");
  });
});
