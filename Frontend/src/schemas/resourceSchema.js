import { z } from "zod";
import { isValidIanaTimezone, parseTimeToMinutes } from "../utils/timezone";

export const timezoneSchema = z.object({
  timezone: z
    .string()
    .trim()
    .min(1, "Please select a canonical IANA timezone.")
    .refine(isValidIanaTimezone, {
      message: "Please select a valid IANA timezone identifier (e.g. Asia/Kolkata).",
    }),
});

export const resourceSchema = z.object({
  name: z
    .string()
    .trim()
    .min(2, "Resource name must contain at least 2 characters.")
    .max(100, "Resource name cannot exceed 100 characters."),
  resourceType: z
    .string()
    .trim()
    .min(2, "Resource type must contain at least 2 characters.")
    .max(40, "Resource type cannot exceed 40 characters."),
  description: z
    .string()
    .trim()
    .max(1000, "Description cannot exceed 1000 characters.")
    .optional()
    .or(z.literal("")),
  slotIntervalMinutes: z
    .string()
    .trim()
    .optional()
    .or(z.literal(""))
    .refine(
      (val) => {
        if (!val) return true;
        if (!/^\d+$/.test(val)) return false;
        return Number(val) > 0;
      },
      { message: "Slot interval must be a positive whole number of minutes." }
    ),
});

export const operatingHourRowSchema = z
  .object({
    id: z.string().optional(),
    dayOfWeek: z.coerce.number().int().min(0).max(6),
    openTime: z.string().trim().min(1, "Open time is required."),
    closeTime: z.string().trim().min(1, "Close time is required."),
    spansMidnight: z.boolean(),
    isActive: z.boolean(),
  })
  .superRefine((row, ctx) => {
    const openMin = parseTimeToMinutes(row.openTime);
    const closeMin = parseTimeToMinutes(row.closeTime);
    if (openMin === null) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["openTime"],
        message: "Use HH:MM format.",
      });
    }
    if (closeMin === null) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["closeTime"],
        message: "Use HH:MM format.",
      });
    }
    if (openMin === null || closeMin === null) return;

    if (row.spansMidnight) {
      if (closeMin >= openMin) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["closeTime"],
          message: "For overnight windows, close time must be earlier than open time.",
        });
      }
    } else if (closeMin <= openMin) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["closeTime"],
        message: "Close time must be later than open time (or mark overnight).",
      });
    }
  });

export const availabilityConfigSchema = z.object({
  slotIntervalMinutes: z
    .string()
    .trim()
    .optional()
    .or(z.literal(""))
    .refine(
      (val) => {
        if (!val) return true;
        if (!/^\d+$/.test(val)) return false;
        return Number(val) > 0;
      },
      { message: "Slot interval must be a positive whole number of minutes." }
    ),
  hours: z.array(operatingHourRowSchema),
});

export const blackoutFormSchema = z.object({
  blackoutStartLocal: z.string().trim().min(1, "Start date and time are required."),
  blackoutEndLocal: z.string().trim().min(1, "End date and time are required."),
  reason: z
    .string()
    .trim()
    .max(200, "Reason cannot exceed 200 characters.")
    .optional()
    .or(z.literal("")),
});
