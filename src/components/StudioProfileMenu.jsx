import { useEffect, useRef, useState } from "react";

function profileInitials(displayName, email) {
  if (displayName) {
    const parts = displayName.trim().split(/\s+/).filter(Boolean);
    if (parts.length >= 2) {
      return `${parts[0][0] || ""}${parts[1][0] || ""}`.toUpperCase();
    }
    if (parts[0]) return parts[0].slice(0, 2).toUpperCase();
  }
  if (email) return email.slice(0, 2).toUpperCase();
  return "?";
}

function ProfileChevron() {
  return (
    <svg
      className="studio-profile-chevron-icon"
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden
    >
      <path
        d="M6 9l6 6 6-6"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export default function StudioProfileMenu({ user, displayName, onSignOut }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const email = user?.email || "";
  const name =
    displayName ||
    (user?.firstname || user?.first_name
      ? `${user.firstname || user.first_name} ${user.lastname || user.last_name || ""}`.trim()
      : email);
  const shortName = user?.firstname || user?.first_name || name;
  const initials = profileInitials(name, email);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const handleLogout = () => {
    setOpen(false);
    onSignOut?.();
  };

  return (
    <div className="studio-profile-menu" ref={rootRef}>
      <button
        type="button"
        className={`studio-profile-trigger${open ? " is-open" : ""}`}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={`Account menu for ${name || "user"}`}
        title={name || "Account"}
      >
        <span className="studio-profile-avatar" aria-hidden>
          <span className="studio-profile-avatar-text">{initials}</span>
        </span>
        <span className="studio-profile-name">{shortName || "Account"}</span>
        <span className="studio-profile-chevron" aria-hidden>
          <ProfileChevron />
        </span>
      </button>

      {open && (
        <div className="studio-profile-dropdown" role="menu">
          <div className="studio-profile-dropdown-item studio-profile-dropdown-item--static" role="none">
            <span className="studio-profile-dropdown-name">{name || "Signed in"}</span>
            {email ? <span className="studio-profile-dropdown-email">{email}</span> : null}
          </div>
          <div className="studio-profile-dropdown-divider" role="separator" />
          <button
            type="button"
            className="studio-profile-dropdown-item studio-profile-dropdown-item--action"
            role="menuitem"
            onClick={handleLogout}
          >
            Logout
          </button>
        </div>
      )}
    </div>
  );
}
