import { z } from "zod";

export const SERVICE_CATEGORIES = [
  "Venue",
  "Catering",
  "Photography",
  "Decoration",
  "Entertainment",
  "Other",
];

export const serviceSchema = z.object({
  title: z
    .string()
    .trim()
    .min(2, "Service title must contain at least 2 characters.")
    .max(120, "Service title cannot exceed 120 characters."),
  category: z.string().min(1, "Please select a category."),
  description: z
    .string()
    .trim()
    .max(1000, "Description cannot exceed 1000 characters.")
    .optional()
    .or(z.literal("")),
  price: z
    .string()
    .trim()
    .min(1, "Price is required.")
    .refine(
      (val) => /^\d+(\.\d{1,2})?$/.test(val) && Number(val) >= 0,
      { message: "Price must be a non-negative amount (up to 2 decimal places)." }
    ),
  durationMinutes: z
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
      { message: "Duration must be a positive whole number of minutes." }
    ),
  resourceIds: z.array(z.string()).default([]),
  isActive: z.boolean().default(true),
});
