import * as React from "react";
import { Eye, EyeOff } from "lucide-react";
import { Input } from "./input";
import { cn } from "@/lib/utils";

const PasswordInput = React.forwardRef(({ className, id, disabled, ...props }, ref) => {
  const generatedId = React.useId();
  const inputId = id || generatedId;
  const [visible, setVisible] = React.useState(false);

  React.useEffect(() => {
    if (props.value === "" || disabled) setVisible(false);
  }, [props.value, disabled]);

  return (
    <div className="relative w-full">
      <Input
        autoComplete="current-password"
        {...props}
        id={inputId}
        ref={ref}
        disabled={disabled}
        type={visible ? "text" : "password"}
        className={cn(className, "pr-12")}
      />
      <button
        type="button"
        disabled={disabled}
        aria-controls={inputId}
        aria-label={visible ? "Şifreyi gizle" : "Şifreyi göster"}
        aria-pressed={visible}
        data-testid={props["data-testid"] ? `${props["data-testid"]}-visibility-toggle` : undefined}
        onClick={() => setVisible((previous) => !previous)}
        className="absolute right-1 top-1/2 flex h-8 w-9 -translate-y-1/2 items-center justify-center rounded text-slate-500 hover:text-[#0F172A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#C5A059] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {visible ? <EyeOff className="h-[19px] w-[19px]" aria-hidden="true" /> : <Eye className="h-[19px] w-[19px]" aria-hidden="true" />}
      </button>
    </div>
  );
});
PasswordInput.displayName = "PasswordInput";

export { PasswordInput };
