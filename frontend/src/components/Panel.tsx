import type { ReactNode } from "react";

export function Panel({
  title,
  icon,
  action,
  children,
  className = "",
  bodyClassName = "p-4 sm:p-5",
  as: Tag = "section",
  id,
  ...rest
}: {
  title?: ReactNode;
  icon?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  as?: "section" | "div" | "article";
  id?: string;
  "data-testid"?: string;
}) {
  const headingId = id ? `${id}-title` : undefined;
  return (
    <Tag
      className={`panel min-w-0 ${className}`}
      aria-labelledby={title ? headingId : undefined}
      id={id}
      {...rest}
    >
      {title ? (
        <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-rim/70 px-4 py-3 sm:px-5">
          <h2 className="panel-title" id={headingId}>
            {icon ? <span aria-hidden="true">{icon}</span> : null}
            {title}
          </h2>
          {action}
        </header>
      ) : null}
      <div className={bodyClassName}>{children}</div>
    </Tag>
  );
}
