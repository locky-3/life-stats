import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <div className="panel mx-auto max-w-lg p-8 text-center">
      <p className="font-display text-6xl text-gold">404</p>
      <h1 className="mt-2 text-xl">This path leads nowhere</h1>
      <p className="mt-2 text-sm text-ink-soft">
        The map has no such place. Head back to your character sheet.
      </p>
      <Link to="/" className="btn btn-primary mt-5">
        Return to the sheet
      </Link>
    </div>
  );
}
