import { useEffect, useRef, useState } from "react";
import { LogOut, Mail, Settings, User, Users } from "lucide-react";
import { ASSETS } from "../../assets";

interface ProfileMenuProps {
  onOpenSettings: () => void;
  onLogout: () => void;
}

export function ProfileMenu({ onOpenSettings, onLogout }: ProfileMenuProps) {
  const [open, setOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleOutside(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    if (open) {
      window.addEventListener("mousedown", handleOutside);
      return () => window.removeEventListener("mousedown", handleOutside);
    }
  }, [open]);

  return (
    <div ref={menuRef} className="relative flex items-center">
      <button
        type="button"
        aria-label="Account menu"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className="group/avatar relative flex items-center justify-center cursor-pointer rounded-full focus:outline-none"
      >
        {/* Animated Story Ring */}
        <div className="absolute -inset-1 animate-[spin_3s_linear_infinite] rounded-full bg-linear-to-tr from-yellow-400 via-fuchsia-500 to-violet-600 opacity-75 blur-xs transition-all duration-500 group-hover/avatar:opacity-100 group-hover/avatar:blur-sm" />

        {/* Main Avatar */}
        <div className="relative size-9 rounded-full ring-2 ring-white overflow-hidden bg-[#f5f5f5] transition-transform duration-500 group-hover/avatar:scale-95">
          <img
            src={ASSETS.userAvatar}
            alt="User profile"
            className="size-full object-cover"
          />
        </div>
      </button>

      {open && (
        <div
          data-name="Profile/Dropdown"
          className="absolute right-0 top-[46px] z-40 w-[190px] rounded-[16px] border border-[#ececec] bg-white p-[6px] shadow-lg"
        >
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              onOpenSettings();
            }}
            className="flex w-full items-center gap-2 rounded-[10px] px-3 py-2 text-left text-[13px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
          >
            <User size={15} />
            <span>Profile</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              onOpenSettings();
            }}
            className="flex w-full items-center gap-2 rounded-[10px] px-3 py-2 text-left text-[13px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
          >
            <Settings size={15} />
            <span>Settings</span>
          </button>
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="flex w-full items-center gap-2 rounded-[10px] px-3 py-2 text-left text-[13px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
          >
            <Users size={15} />
            <span>Teams</span>
          </button>
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="flex w-full items-center gap-2 rounded-[10px] px-3 py-2 text-left text-[13px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
          >
            <Mail size={15} />
            <span>Invite</span>
          </button>
          <div className="my-1 h-px bg-[#ececef]" />
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              onLogout();
            }}
            className="flex w-full items-center gap-2 rounded-[10px] px-3 py-2 text-left text-[13px] font-medium text-[#ef4444] hover:bg-[#fef2f2] cursor-pointer"
          >
            <LogOut size={15} />
            <span>Logout</span>
          </button>
        </div>
      )}
    </div>
  );
}
