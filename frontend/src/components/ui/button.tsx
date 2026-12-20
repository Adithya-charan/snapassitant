import { cva, type VariantProps } from "class-variance-authority";
import { forwardRef, type ButtonHTMLAttributes } from "react";
import { cn } from "@/lib/cn";

const button = cva(
  "inline-flex items-center justify-center gap-2 font-bold transition-all duration-base ease-ts disabled:opacity-50 disabled:pointer-events-none select-none",
  {
    variants: {
      variant: {
        primary: "bg-primary text-on-primary rounded-btn shadow-pink hover:brightness-110 active:brightness-95",
        secondary: "bg-on-surface text-background rounded-btn shadow-sm hover:bg-on-surface-variant",
        tertiary: "bg-on-surface-variant text-background rounded-full font-normal hover:bg-on-surface",
        outline: "bg-surface-high text-on-surface rounded-btn border border-outline-strong hover:bg-surface",
        ghost: "text-on-surface-variant hover:text-on-surface font-semibold rounded-btn",
        danger: "bg-danger/15 text-danger rounded-btn hover:bg-danger/25",
      },
      size: {
        lg: "h-14 px-8 text-base",       // DESIGN.md: 56px / 16px 32px
        md: "h-11 px-5 text-[15px]",     // compact (44px touch target) for dense UI
        sm: "h-9 px-3 text-sm",
        icon: "h-11 w-11",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof button> {}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(({ className, variant, size, ...p }, ref) => (
  <button ref={ref} className={cn(button({ variant, size }), className)} {...p} />
));
Button.displayName = "Button";
