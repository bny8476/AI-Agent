import type { ReactElement } from "react";
import { Avatar as AvatarPrimitive } from "@base-ui/react/avatar";
import { Menu as MenuPrimitive } from "@base-ui/react/menu";
import {
  UserIcon,
  SettingsIcon,
  CreditCardIcon,
  UsersIcon,
  SquarePenIcon,
  CirclePlusIcon,
  LogOutIcon,
} from "lucide-react";

function cn(...classes: Array<unknown>) {
  return classes.filter((c): c is string => typeof c === "string" && c.length > 0).join(" ");
}

function Avatar({
  className,
  size = "default",
  ...props
}: AvatarPrimitive.Root.Props & {
  size?: "default" | "sm" | "lg";
}) {
  return (
    <AvatarPrimitive.Root
      data-slot="avatar"
      data-size={size}
      className={cn(
        "group/avatar relative flex size-8 shrink-0 rounded-full select-none after:absolute after:inset-0 after:rounded-full after:border after:border-black/10 data-[size=lg]:size-10 data-[size=sm]:size-6",
        className
      )}
      {...props}
    />
  );
}

function AvatarImage({ className, ...props }: AvatarPrimitive.Image.Props) {
  return (
    <AvatarPrimitive.Image
      data-slot="avatar-image"
      className={cn("aspect-square size-full rounded-full object-cover", className)}
      {...props}
    />
  );
}

function AvatarFallback({
  className,
  ...props
}: AvatarPrimitive.Fallback.Props) {
  return (
    <AvatarPrimitive.Fallback
      data-slot="avatar-fallback"
      className={cn(
        "flex size-full items-center justify-center rounded-full bg-[#f5f5f5] text-sm text-[#6b7280] group-data-[size=sm]/avatar:text-xs",
        className
      )}
      {...props}
    />
  );
}

function DropdownMenu({ ...props }: MenuPrimitive.Root.Props) {
  return <MenuPrimitive.Root data-slot="dropdown-menu" {...props} />;
}

function DropdownMenuTrigger({ ...props }: MenuPrimitive.Trigger.Props) {
  return <MenuPrimitive.Trigger data-slot="dropdown-menu-trigger" {...props} />;
}

function DropdownMenuContent({
  align = "start",
  alignOffset = 0,
  side = "bottom",
  sideOffset = 4,
  className,
  ...props
}: MenuPrimitive.Popup.Props &
  Pick<
    MenuPrimitive.Positioner.Props,
    "align" | "alignOffset" | "side" | "sideOffset"
  >) {
  return (
    <MenuPrimitive.Portal>
      <MenuPrimitive.Positioner
        className="isolate z-50 outline-none"
        align={align}
        alignOffset={alignOffset}
        side={side}
        sideOffset={sideOffset}
      >
        <MenuPrimitive.Popup
          data-slot="dropdown-menu-content"
          className={cn(
            "z-50 min-w-32 overflow-x-hidden overflow-y-auto rounded-xl bg-white dark:bg-[#18181b] p-1 text-[#0d0d0d] dark:text-white shadow-lg ring-1 ring-black/10 dark:ring-white/15 outline-none",
            className
          )}
          {...props}
        />
      </MenuPrimitive.Positioner>
    </MenuPrimitive.Portal>
  );
}

function DropdownMenuGroup({ ...props }: MenuPrimitive.Group.Props) {
  return <MenuPrimitive.Group data-slot="dropdown-menu-group" {...props} />;
}

function DropdownMenuLabel({
  className,
  inset,
  ...props
}: MenuPrimitive.GroupLabel.Props & {
  inset?: boolean;
}) {
  return (
    <MenuPrimitive.GroupLabel
      data-slot="dropdown-menu-label"
      data-inset={inset}
      className={cn(
        "px-1.5 py-1 text-xs font-medium text-[#6b7280]",
        className
      )}
      {...props}
    />
  );
}

function DropdownMenuItem({
  className,
  inset,
  variant = "default",
  ...props
}: MenuPrimitive.Item.Props & {
  inset?: boolean;
  variant?: "default" | "destructive";
}) {
  return (
    <MenuPrimitive.Item
      data-slot="dropdown-menu-item"
      data-inset={inset}
      data-variant={variant}
      className={cn(
        "relative flex cursor-pointer items-center gap-1.5 rounded-lg px-1.5 py-1 text-sm outline-none select-none hover:bg-[#f5f5f5] dark:hover:bg-white/10 data-[variant=destructive]:text-red-600 dark:data-[variant=destructive]:text-red-400 data-[variant=destructive]:hover:bg-red-50 dark:data-[variant=destructive]:hover:bg-red-500/15",
        className
      )}
      {...props}
    />
  );
}

function DropdownMenuSeparator({
  className,
  ...props
}: MenuPrimitive.Separator.Props) {
  return (
    <MenuPrimitive.Separator
      data-slot="dropdown-menu-separator"
      className={cn("-mx-1 my-1 h-px bg-black/10 dark:bg-white/10", className)}
      {...props}
    />
  );
}

type Props = {
  trigger: ReactElement;
  defaultOpen?: boolean;
  align?: "start" | "center" | "end";
  onOpenSettings?: () => void;
  onLogout?: () => void;
};

const ProfileDropdown = ({
  trigger,
  defaultOpen,
  align = "end",
  onOpenSettings,
  onLogout,
}: Props) => {
  return (
    <DropdownMenu defaultOpen={defaultOpen}>
      <DropdownMenuTrigger render={trigger} />
      <DropdownMenuContent className="w-56" align={align || "end"}>
        <DropdownMenuGroup>
          <DropdownMenuLabel className="flex items-center gap-2.5 px-2.5 py-1.5 font-normal">
            <div className="relative">
              <Avatar size="default">
                <AvatarImage
                  src="https://cdn.21st.dev/assets/mirror/03/03a7fd80e48b0c266374a64bc634dbbb85582fd0dd77c1a27ecff4bb5406ff81.png"
                  alt="User"
                />
                <AvatarFallback>U</AvatarFallback>
              </Avatar>
              <span className="absolute right-0 bottom-0 block size-2 rounded-full bg-green-600 ring-2 ring-white dark:ring-[#18181b]" />
            </div>
            <div className="flex flex-1 flex-col items-start">
              <span className="text-xs font-semibold text-[#0d0d0d] dark:text-white">MyCodeAI User</span>
              <span className="text-[11px] text-[#6b7280] dark:text-white/60">Signed in</span>
            </div>
          </DropdownMenuLabel>
        </DropdownMenuGroup>

        <DropdownMenuSeparator />

        <DropdownMenuGroup>
          <DropdownMenuItem onClick={onOpenSettings} className="gap-2 px-2.5 py-1.5 text-xs">
            <UserIcon className="size-3.5 text-[#0d0d0d] dark:text-white/80" />
            <span>My account</span>
          </DropdownMenuItem>
          <DropdownMenuItem onClick={onOpenSettings} className="gap-2 px-2.5 py-1.5 text-xs">
            <SettingsIcon className="size-3.5 text-[#0d0d0d] dark:text-white/80" />
            <span>Settings</span>
          </DropdownMenuItem>
          <DropdownMenuItem className="gap-2 px-2.5 py-1.5 text-xs">
            <CreditCardIcon className="size-3.5 text-[#0d0d0d] dark:text-white/80" />
            <span>Billing</span>
          </DropdownMenuItem>
        </DropdownMenuGroup>

        <DropdownMenuSeparator />

        <DropdownMenuGroup>
          <DropdownMenuItem className="gap-2 px-2.5 py-1.5 text-xs">
            <UsersIcon className="size-3.5 text-[#0d0d0d] dark:text-white/80" />
            <span>Manage team</span>
          </DropdownMenuItem>
          <DropdownMenuItem className="gap-2 px-2.5 py-1.5 text-xs">
            <SquarePenIcon className="size-3.5 text-[#0d0d0d] dark:text-white/80" />
            <span>Customization</span>
          </DropdownMenuItem>
          <DropdownMenuItem className="gap-2 px-2.5 py-1.5 text-xs">
            <CirclePlusIcon className="size-3.5 text-[#0d0d0d] dark:text-white/80" />
            <span>Add team account</span>
          </DropdownMenuItem>
        </DropdownMenuGroup>

        <DropdownMenuSeparator />

        <DropdownMenuGroup>
          <DropdownMenuItem
            variant="destructive"
            onClick={onLogout}
            className="gap-2 px-2.5 py-1.5 text-xs"
          >
            <LogOutIcon className="size-3.5" />
            <span>Logout</span>
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
};

export { Avatar, AvatarImage, AvatarFallback };

export default ProfileDropdown;
