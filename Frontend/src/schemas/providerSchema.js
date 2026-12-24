
import { z } from "zod";

export const providerSchema = z.object({
  businessName: z
    .string()
    .trim()
    .min(2, "Business name must contain at least 2 characters.")
    .max(100, "Business name cannot exceed 100 characters."),

  contactPerson: z
    .string()
    .trim()
    .min(2, "Contact person name is required.")
    .max(80, "Name cannot exceed 80 characters."),

  email: z
    .string()
    .trim()
    .email("Please enter a valid email address."),

  phone: z
    .string()
    .trim()
    .regex(/^\+?[0-9]{10,15}$/, "Please enter a valid phone number."),

  serviceCategory: z
    .string()
    .min(1, "Please select a service category."),

  businessLocation: z
    .string()
    .trim()
    .min(3, "Business location is required.")
    .max(200, "Location cannot exceed 200 characters."),

  businessDescription: z
    .string()
    .trim()
    .min(20, "Description must contain at least 20 characters.")
    .max(1000, "Description cannot exceed 1000 characters."),

  termsAccepted: z
    .boolean()
    .refine((value) => value === true, {
      message: "You must accept the Terms & Conditions.",
    }),
});
