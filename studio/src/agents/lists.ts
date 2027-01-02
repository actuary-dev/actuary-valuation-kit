import { cn } from "@/lib/format";

/** The look of a list beside what it opens. */
export const GROUP = "type-overline flex justify-between px-4 pt-3 pb-1 text-text-3";
export const LIST = "scroll-thin max-h-52 overflow-auto px-2 pb-2 @3xl/main:max-h-[40dvh]";
export const QUESTION = "line-clamp-3 text-[13px] leading-[18px] font-medium break-words";
export const item = (open: boolean) => cn("flex flex-col items-start gap-1.5 rounded-md px-2.5 py-2 hover:bg-surface-2", open && "bg-accent-soft hover:bg-accent-soft");
