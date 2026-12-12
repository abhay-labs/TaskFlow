import { Input } from "@/components/ui/input";
import type { CustomFieldDefinitionRead } from "@/types/stage3";

interface CustomFieldInputsProps {
  definitions: CustomFieldDefinitionRead[];
  values: Record<string, unknown>;
  onChange: (fieldKey: string, val: unknown) => void;
  disabled?: boolean;
}

export function CustomFieldInputs({
  definitions,
  values,
  onChange,
  disabled = false,
}: CustomFieldInputsProps) {
  if (definitions.length === 0) return null;

  return (
    <div className="space-y-3">
      {definitions.map((def) => {
        const val = values[def.field_key];
        const label = (
          <label
            htmlFor={`cf-${def.field_key}`}
            className="block text-xs font-medium text-slate-700"
          >
            {def.name}
            {def.is_required && <span className="ml-1 text-rose-600">*</span>}
            <span className="ml-1.5 font-mono text-[10px] text-muted-foreground">
              ({def.field_type})
            </span>
          </label>
        );

        if (def.field_type === "BOOLEAN") {
          return (
            <div key={def.id} className="flex items-center justify-between rounded border px-3 py-2">
              {label}
              <input
                id={`cf-${def.field_key}`}
                type="checkbox"
                disabled={disabled}
                checked={Boolean(val)}
                onChange={(e) => onChange(def.field_key, e.target.checked)}
                className="h-4 w-4 rounded border-slate-300"
              />
            </div>
          );
        }

        if (def.field_type === "SINGLE_SELECT") {
          return (
            <div key={def.id} className="space-y-1">
              {label}
              <select
                id={`cf-${def.field_key}`}
                disabled={disabled}
                value={typeof val === "string" ? val : ""}
                onChange={(e) => onChange(def.field_key, e.target.value || null)}
                className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
              >
                <option value="">-- Select --</option>
                {def.options.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </div>
          );
        }

        if (def.field_type === "MULTI_SELECT") {
          const selected = Array.isArray(val) ? val.map(String) : [];
          return (
            <div key={def.id} className="space-y-1">
              {label}
              <div className="flex flex-wrap gap-2 rounded-md border border-input p-2">
                {def.options.map((opt) => {
                  const checked = selected.includes(opt);
                  return (
                    <label key={opt} className="inline-flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        disabled={disabled}
                        checked={checked}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...selected, opt]
                            : selected.filter((item) => item !== opt);
                          onChange(def.field_key, next);
                        }}
                      />
                      <span>{opt}</span>
                    </label>
                  );
                })}
              </div>
            </div>
          );
        }

        if (def.field_type === "NUMBER") {
          return (
            <div key={def.id} className="space-y-1">
              {label}
              <Input
                id={`cf-${def.field_key}`}
                type="number"
                step="any"
                disabled={disabled}
                value={val !== undefined && val !== null ? String(val) : ""}
                onChange={(e) =>
                  onChange(def.field_key, e.target.value === "" ? null : Number(e.target.value))
                }
              />
            </div>
          );
        }

        if (def.field_type === "DATE") {
          return (
            <div key={def.id} className="space-y-1">
              {label}
              <Input
                id={`cf-${def.field_key}`}
                type="date"
                disabled={disabled}
                value={typeof val === "string" ? val : ""}
                onChange={(e) => onChange(def.field_key, e.target.value || null)}
              />
            </div>
          );
        }

        return (
          <div key={def.id} className="space-y-1">
            {label}
            <Input
              id={`cf-${def.field_key}`}
              type={def.field_type === "URL" ? "url" : "text"}
              disabled={disabled}
              placeholder={def.field_type === "URL" ? "https://..." : ""}
              value={typeof val === "string" ? val : ""}
              onChange={(e) => onChange(def.field_key, e.target.value || null)}
            />
          </div>
        );
      })}
    </div>
  );
}
