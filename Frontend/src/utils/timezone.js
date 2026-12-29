const FALLBACK_TIMEZONES = [
  "UTC",
  "Asia/Kolkata",
  "Asia/Dubai",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Europe/London",
  "Europe/Paris",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "America/Toronto",
  "Australia/Sydney",
];

let cachedTimezones = null;

export function getCanonicalTimezones() {
  if (cachedTimezones) return cachedTimezones;
  try {
    if (typeof Intl.supportedValuesOf === "function") {
      const supported = Intl.supportedValuesOf("timeZone");
      if (Array.isArray(supported) && supported.length > 0) {
        const list = supported.includes("UTC") ? supported : ["UTC", ...supported];
        cachedTimezones = list;
        return cachedTimezones;
      }
    }
  } catch {
    // Fall back to curated IANA list on older environments
  }
  cachedTimezones = FALLBACK_TIMEZONES;
  return cachedTimezones;
}

export function isValidIanaTimezone(timeZone) {
  if (typeof timeZone !== "string" || !timeZone.trim()) return false;
  try {
    Intl.DateTimeFormat("en-US", { timeZone: timeZone.trim() });
    return true;
  } catch {
    return false;
  }
}

function getWallClockParts(utcMs, timeZone) {
  const formatter = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  const map = {};
  for (const part of formatter.formatToParts(new Date(utcMs))) {
    if (part.type !== "literal") {
      map[part.type] = Number(part.value);
    }
  }
  // Guard against rare environments formatting midnight as 24
  if (map.hour === 24) map.hour = 0;
  return map;
}

function getTimezoneOffsetMs(utcMs, timeZone) {
  const parts = getWallClockParts(utcMs, timeZone);
  const asUtc = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
    0
  );
  return asUtc - utcMs;
}

/**
 * Convert a provider-local wall-clock string ("YYYY-MM-DDTHH:mm")
 * interpreted strictly in `timeZone` into a UTC ISO-8601 string.
 * Never falls back to the browser's local timezone.
 *
 * When a local time falls in a DST fall-back overlap (2 distinct UTC instants),
 * `fold` must be explicitly provided as 0 (earlier) or 1 (later).
 */
export function zonedDateTimeToUtcIso(localDateTimeStr, timeZone, fold = null) {
  if (!isValidIanaTimezone(timeZone)) {
    return {
      iso: null,
      ambiguous: false,
      occurrences: [],
      error: "Configure a valid provider IANA timezone before adding blackout ranges.",
    };
  }

  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(
    String(localDateTimeStr || "").trim()
  );
  if (!match) {
    return {
      iso: null,
      ambiguous: false,
      occurrences: [],
      error: "Enter a valid date and time.",
    };
  }

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = match[6] ? Number(match[6]) : 0;

  if (month < 1 || month > 12 || day < 1 || day > 31 || hour > 23 || minute > 59) {
    return {
      iso: null,
      ambiguous: false,
      occurrences: [],
      error: "Enter a valid calendar date and time.",
    };
  }

  // Strictly validate real calendar dates (rejects 2026-02-31, 2026-04-31, etc.)
  const calendarDate = new Date(Date.UTC(year, month - 1, day));
  if (
    calendarDate.getUTCFullYear() !== year ||
    calendarDate.getUTCMonth() !== month - 1 ||
    calendarDate.getUTCDate() !== day
  ) {
    return {
      iso: null,
      ambiguous: false,
      occurrences: [],
      error: `Invalid calendar date (${match[1]}-${match[2]}-${match[3]}). Please enter a valid date.`,
    };
  }

  const targetWallUtc = Date.UTC(year, month - 1, day, hour, minute, second, 0);

  const matchesTarget = (p) =>
    p.year === year &&
    p.month === month &&
    p.day === day &&
    p.hour === hour &&
    p.minute === minute &&
    p.second === second;

  // Evaluate surrounding timezone offsets (handles 30-min and 60-min DST transitions)
  const candidateSet = new Set();
  const offsets = [
    getTimezoneOffsetMs(targetWallUtc - 86400000, timeZone),
    getTimezoneOffsetMs(targetWallUtc, timeZone),
    getTimezoneOffsetMs(targetWallUtc + 86400000, timeZone),
  ];

  for (const offsetMs of new Set(offsets)) {
    const candidateUtc = targetWallUtc - offsetMs;
    if (matchesTarget(getWallClockParts(candidateUtc, timeZone))) {
      candidateSet.add(candidateUtc);
    }
  }

  const sortedUtcMs = [...candidateSet].sort((a, b) => a - b);

  if (sortedUtcMs.length === 0) {
    return {
      iso: null,
      ambiguous: false,
      occurrences: [],
      error: `This local time does not exist in ${timeZone} due to a daylight-saving transition.`,
    };
  }

  const occurrences = sortedUtcMs.map((utcMs, idx) => {
    const iso = new Date(utcMs).toISOString();
    return {
      fold: idx,
      iso,
      label: formatInTimezone(iso, timeZone),
    };
  });

  if (occurrences.length === 1) {
    return {
      iso: occurrences[0].iso,
      ambiguous: false,
      occurrences,
      error: null,
    };
  }

  // Genuinely ambiguous fall-back time: NEVER silently pick an occurrence
  if (fold !== 0 && fold !== 1) {
    return {
      iso: null,
      ambiguous: true,
      occurrences,
      error: `This local time occurs twice in ${timeZone} due to a daylight-saving fall-back. Please select either the earlier or later occurrence.`,
    };
  }

  const selected = occurrences[fold] || null;
  if (!selected) {
    return {
      iso: null,
      ambiguous: true,
      occurrences,
      error: "Please select a valid occurrence for this ambiguous local time.",
    };
  }

  return {
    iso: selected.iso,
    ambiguous: true,
    occurrences,
    error: null,
  };
}

export function formatInTimezone(utcIso, timeZone) {
  if (!utcIso) return "—";
  if (!isValidIanaTimezone(timeZone)) return `${utcIso} (timezone not configured)`;
  try {
    return new Intl.DateTimeFormat("en-IN", {
      timeZone,
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
      timeZoneName: "short",
    }).format(new Date(utcIso));
  } catch {
    return utcIso;
  }
}

/**
 * Format a UTC booking slot pair strictly in the provider's IANA timezone.
 * Same-day example:       "2026-12-29, 12:00 AM – 05:00 AM IST"
 * Cross-midnight example: "2026-12-29, 10:00 PM – 2026-12-30, 05:00 AM IST"
 * Falls back honestly to UTC if no valid provider timezone is available.
 */
export function formatBookingSlotRange(slotStartIso, slotEndIso, timeZone) {
  if (!slotStartIso || !slotEndIso) return "—";
  const effectiveTz = isValidIanaTimezone(timeZone) ? timeZone : "UTC";

  const extractParts = (iso) => {
    const formatter = new Intl.DateTimeFormat("en-IN", {
      timeZone: effectiveTz,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
      timeZoneName: "short",
    });
    const map = {};
    for (const part of formatter.formatToParts(new Date(iso))) {
      if (part.type !== "literal") {
        map[part.type] = part.value;
      }
    }
    return {
      dateStr: `${map.year}-${map.month}-${map.day}`,
      timeStr: `${map.hour}:${map.minute} ${String(map.dayPeriod || "").toUpperCase()}`.trim(),
      tzLabel: effectiveTz === "UTC" ? "UTC" : map.timeZoneName || effectiveTz,
    };
  };

  try {
    const start = extractParts(slotStartIso);
    const end = extractParts(slotEndIso);
    const tzLabel =
      start.tzLabel === end.tzLabel
        ? start.tzLabel
        : `${start.tzLabel}/${end.tzLabel}`;

    if (start.dateStr === end.dateStr) {
      return `${start.dateStr}, ${start.timeStr} – ${end.timeStr} ${tzLabel}`;
    }
    return `${start.dateStr}, ${start.timeStr} – ${end.dateStr}, ${end.timeStr} ${tzLabel}`;
  } catch {
    return `${slotStartIso} – ${slotEndIso} UTC`;
  }
}

export const DAY_OPTIONS = [
  { value: 0, label: "Monday", short: "Mon" },
  { value: 1, label: "Tuesday", short: "Tue" },
  { value: 2, label: "Wednesday", short: "Wed" },
  { value: 3, label: "Thursday", short: "Thu" },
  { value: 4, label: "Friday", short: "Fri" },
  { value: 5, label: "Saturday", short: "Sat" },
  { value: 6, label: "Sunday", short: "Sun" },
];

export function parseTimeToMinutes(timeStr) {
  const match = /^(\d{2}):(\d{2})(?::\d{2})?$/.exec(String(timeStr || "").trim());
  if (!match) return null;
  const h = Number(match[1]);
  const m = Number(match[2]);
  if (h < 0 || h > 23 || m < 0 || m > 59) return null;
  return h * 60 + m;
}

/**
 * Validates active operating hour windows across the full 7-day cycle
 * (including spansMidnight windows spilling into the next day and Sunday->Monday).
 * Returns an array of human-readable error strings (empty when valid).
 */
export function validateOperatingHourWindows(hours = []) {
  const errors = [];
  const WEEK_MINUTES = 7 * 1440;
  const segments = [];

  hours.forEach((row, index) => {
    if (!row.isActive) return;

    const openMin = parseTimeToMinutes(row.openTime);
    const closeMin = parseTimeToMinutes(row.closeTime);
    const dayLabel = DAY_OPTIONS[row.dayOfWeek]?.label || `Day ${row.dayOfWeek}`;

    if (openMin === null || closeMin === null) {
      errors.push(`Row ${index + 1} (${dayLabel}): enter valid HH:MM open and close times.`);
      return;
    }

    if (row.spansMidnight) {
      if (closeMin >= openMin) {
        errors.push(
          `Row ${index + 1} (${dayLabel}): overnight close time must be earlier than open time.`
        );
        return;
      }
      const start = row.dayOfWeek * 1440 + openMin;
      const end = (row.dayOfWeek + 1) * 1440 + closeMin;
      if (end > WEEK_MINUTES) {
        segments.push({ start, end: WEEK_MINUTES, index, dayLabel });
        segments.push({ start: 0, end: end - WEEK_MINUTES, index, dayLabel });
      } else {
        segments.push({ start, end, index, dayLabel });
      }
    } else {
      if (closeMin <= openMin) {
        errors.push(
          `Row ${index + 1} (${dayLabel}): close time must be later than open time (or enable overnight).`
        );
        return;
      }
      segments.push({
        start: row.dayOfWeek * 1440 + openMin,
        end: row.dayOfWeek * 1440 + closeMin,
        index,
        dayLabel,
      });
    }
  });

  segments.sort((a, b) => a.start - b.start || a.end - b.end);
  for (let i = 1; i < segments.length; i += 1) {
    const prev = segments[i - 1];
    const curr = segments[i];
    if (prev.end > curr.start && prev.index !== curr.index) {
      errors.push(
        `Overlapping operating windows detected between Row ${prev.index + 1} (${prev.dayLabel}) and Row ${curr.index + 1} (${curr.dayLabel}).`
      );
    }
  }

  return [...new Set(errors)];
}
