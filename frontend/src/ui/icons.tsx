import React from 'react';

export interface IconProps extends Omit<React.SVGProps<SVGSVGElement>, 'color' | 'size'> {
  /** Размер в px (по умолчанию 24). */
  size?: number;
  /** Цвет; по умолчанию currentColor. */
  color?: string;
}

/** Все иконки: сетка 24px, stroke 1.75, round caps/joins, currentColor. */
function make(name: string, children: React.ReactNode) {
  const Icon = ({ size = 24, color = 'currentColor', ...rest }: IconProps) => (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  );
  Icon.displayName = name;
  return Icon;
}

export const IconBack = make('IconBack', <path d="M15 5l-7 7 7 7" />);
export const IconChevronRight = make('IconChevronRight', <path d="M9 5l7 7-7 7" />);
export const IconChevronDown = make('IconChevronDown', <path d="M5 9l7 7 7-7" />);
export const IconChevronUp = make('IconChevronUp', <path d="M5 15l7-7 7 7" />);
export const IconSave = make('IconSave', <>
  <path d="M5 4h11l3 3v13H5z" /><path d="M8 4v5h7V4" /><path d="M8 20v-6h8v6" />
</>);
export const IconUpload = make('IconUpload', <>
  <path d="M12 16V4" /><path d="M7 9l5-5 5 5" /><path d="M5 20h14" />
</>);
export const IconDownload = make('IconDownload', <>
  <path d="M12 4v12" /><path d="M7 11l5 5 5-5" /><path d="M5 20h14" />
</>);
export const IconUndo = make('IconUndo', <>
  <path d="M9 14L4 9l5-5" /><path d="M4 9h9a6 6 0 010 12h-3" />
</>);
export const IconRedo = make('IconRedo', <>
  <path d="M15 14l5-5-5-5" /><path d="M20 9h-9a6 6 0 000 12h3" />
</>);
export const IconRoute = make('IconRoute', <>
  <circle cx="6" cy="18" r="2.5" /><circle cx="18" cy="6" r="2.5" />
  <path d="M8.5 18H15a3 3 0 000-6H9a3 3 0 010-6h6.5" />
</>);
export const IconCheck = make('IconCheck', <path d="M5 12.5l4.5 4.5L19 7" />);
/** Проверка плана на экране: блокнот с галочкой. */
export const IconChecklist = make('IconChecklist', <>
  <path d="M9 4h6a1 1 0 011 1v1H8V5a1 1 0 011-1z" />
  <path d="M8 6H6.5A1.5 1.5 0 005 7.5v12A1.5 1.5 0 006.5 21h11a1.5 1.5 0 001.5-1.5v-12A1.5 1.5 0 0017.5 6H16" />
  <path d="M8.5 14l2.5 2.5 4.5-5" />
</>);
/** Проверка данных в базе: база данных с галочкой. */
export const IconDatabaseCheck = make('IconDatabaseCheck', <>
  <ellipse cx="12" cy="6" rx="7.5" ry="3" />
  <path d="M4.5 6v12c0 1.66 3.36 3 7.5 3" />
  <path d="M19.5 6v5" />
  <path d="M4.5 12c0 1.66 3.36 3 7.5 3" />
  <path d="M14.5 17.5l2.5 2.5 4.5-5" />
</>);
export const IconCheckCircle = make('IconCheckCircle', <>
  <circle cx="12" cy="12" r="9" /><path d="M8 12.5l3 3 5-6" />
</>);
export const IconLayers = make('IconLayers', <>
  <path d="M12 3l9 5-9 5-9-5z" /><path d="M3 12.5l9 5 9-5" /><path d="M3 17l9 5 9-5" />
</>);
export const IconZoomIn = make('IconZoomIn', <>
  <circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" /><path d="M11 8v6M8 11h6" />
</>);
export const IconZoomOut = make('IconZoomOut', <>
  <circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" /><path d="M8 11h6" />
</>);
export const IconFit = make('IconFit', <>
  <path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" />
</>);
export const IconClose = make('IconClose', <path d="M6 6l12 12M18 6L6 18" />);
export const IconPlus = make('IconPlus', <path d="M12 5v14M5 12h14" />);
export const IconMinus = make('IconMinus', <path d="M5 12h14" />);
export const IconTrash = make('IconTrash', <>
  <path d="M4 7h16" /><path d="M9 7V4h6v3" /><path d="M6 7l1 13h10l1-13" /><path d="M10 11v6M14 11v6" />
</>);
export const IconEdit = make('IconEdit', <>
  <path d="M4 20h4L19 9a2.8 2.8 0 00-4-4L4 16z" /><path d="M13.5 6.5l4 4" />
</>);
export const IconLink = make('IconLink', <>
  <circle cx="5.5" cy="12" r="2.5" /><circle cx="18.5" cy="12" r="2.5" /><path d="M8 12h8" />
</>);
export const IconEntry = make('IconEntry', <>
  <path d="M14 4h5v16h-5" /><path d="M4 12h10" /><path d="M10 8l4 4-4 4" />
</>);
export const IconPolygon = make('IconPolygon', <path d="M12 3l8 6-3 11H7L4 9z" />);
export const IconRuler = make('IconRuler', <>
  <path d="M3 17L17 3l4 4L7 21z" /><path d="M7 13l2 2M10 10l2 2M13 7l2 2" />
</>);
export const IconEye = make('IconEye', <>
  <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" />
</>);
export const IconEyeOff = make('IconEyeOff', <>
  <path d="M4 4l16 16" /><path d="M9.9 5.2A9.6 9.6 0 0112 5c6.5 0 10 7 10 7a17 17 0 01-3.2 4M6.3 7.3A16 16 0 002 12s3.5 7 10 7c1.5 0 2.8-.3 4-.9" /><path d="M10 10a3 3 0 004 4" />
</>);
export const IconWarning = make('IconWarning', <>
  <path d="M12 3.5L2.5 20h19z" /><path d="M12 10v4.5" /><path d="M12 17.5v.01" />
</>);
export const IconInfo = make('IconInfo', <>
  <circle cx="12" cy="12" r="9" /><path d="M12 11v5.5" /><path d="M12 7.5v.01" />
</>);
export const IconError = make('IconError', <>
  <circle cx="12" cy="12" r="9" /><path d="M12 7.5v5" /><path d="M12 16v.01" />
</>);
export const IconSearch = make('IconSearch', <>
  <circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" />
</>);
export const IconFile = make('IconFile', <>
  <path d="M6 3h8l5 5v13H6z" /><path d="M14 3v5h5" />
</>);
export const IconImage = make('IconImage', <>
  <rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="9" cy="10" r="1.75" /><path d="M21 16l-5-5-9 9" />
</>);
export const IconMenu = make('IconMenu', <path d="M4 7h16M4 12h16M4 17h16" />);
export const IconSettings = make('IconSettings', <>
  <path d="M4 7h10M18 7h2M4 17h2M10 17h10" /><circle cx="16" cy="7" r="2" /><circle cx="8" cy="17" r="2" />
</>);
export const IconLogout = make('IconLogout', <>
  <path d="M10 4H5v16h5" /><path d="M10 12h10" /><path d="M16 8l4 4-4 4" />
</>);
export const IconHelp = make('IconHelp', <>
  <circle cx="12" cy="12" r="9" /><path d="M9.5 9.5a2.5 2.5 0 114 2c-.9.6-1.5 1.1-1.5 2.2" /><path d="M12 17v.01" />
</>);
export const IconCursor = make('IconCursor', <path d="M5 3l14 7-6 2-2 6z" />);
export const IconMove = make('IconMove', <>
  <path d="M12 3v18M3 12h18" /><path d="M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3" />
</>);

/* ---- Типы узлов: различимы по форме, не только по цвету ---- */
export const IconNodeRoom = make('IconNodeRoom', <>
  <rect x="4" y="4" width="16" height="16" rx="2" /><path d="M9 20v-5h6v5" />
</>);
export const IconNodeCorridor = make('IconNodeCorridor', <>
  <path d="M3 12h18" /><path d="M7 8l-4 4 4 4M17 8l4 4-4 4" />
</>);
export const IconNodeStairs = make('IconNodeStairs', <path d="M4 20h4v-4h4v-4h4V8h4" />);
export const IconNodeElevator = make('IconNodeElevator', <>
  <rect x="4" y="3" width="16" height="18" rx="2" /><path d="M9 10l3-3 3 3M9 14l3 3 3-3" />
</>);
export const IconNodeExit = make('IconNodeExit', <>
  <path d="M10 4H5v16h5" /><path d="M9 12h11" /><path d="M16 8l4 4-4 4" />
</>);
export const IconNodeToilet = make('IconNodeToilet', <>
  <circle cx="8" cy="5.5" r="1.75" /><circle cx="16" cy="5.5" r="1.75" />
  <path d="M8 9v11M5 9h6l-1 5H6zM16 9v11M13 14l3-5 3 5z" />
</>);
export const IconNodePassage = make('IconNodePassage', <>
  <path d="M5 21V8a7 7 0 0114 0v13" /><path d="M9 21v-8h6v8" />
</>);

export type NodeTypeKey = 'room' | 'corridor' | 'stairs' | 'elevator' | 'exit' | 'toilet' | 'passage';

export const NODE_TYPE_ICON: Record<NodeTypeKey, (p: IconProps) => React.JSX.Element> = {
  room: IconNodeRoom,
  corridor: IconNodeCorridor,
  stairs: IconNodeStairs,
  elevator: IconNodeElevator,
  exit: IconNodeExit,
  toilet: IconNodeToilet,
  passage: IconNodePassage,
};

/** Русские названия типов узлов. */
export const NODE_TYPE_LABEL: Record<NodeTypeKey, string> = {
  room: 'Помещение',
  corridor: 'Коридор',
  stairs: 'Лестница',
  elevator: 'Лифт',
  exit: 'Выход',
  toilet: 'Туалет',
  passage: 'Проход',
};

/** Иконка типа узла, окрашенная токеном --node-<type> (если color не задан). */
export function NodeTypeIcon({ type, size = 24, color, ...rest }: IconProps & { type: NodeTypeKey }) {
  const Cmp = NODE_TYPE_ICON[type];
  return <Cmp size={size} color={color ?? `var(--node-${type})`} {...rest} />;
}

export const ICONS = {
  back: IconBack, chevronRight: IconChevronRight, chevronDown: IconChevronDown, chevronUp: IconChevronUp,
  save: IconSave, upload: IconUpload, download: IconDownload, undo: IconUndo, redo: IconRedo,
  route: IconRoute, check: IconCheck, checkCircle: IconCheckCircle, layers: IconLayers,
  zoomIn: IconZoomIn, zoomOut: IconZoomOut, fit: IconFit, close: IconClose, plus: IconPlus, minus: IconMinus,
  trash: IconTrash, edit: IconEdit, link: IconLink, entry: IconEntry, polygon: IconPolygon, ruler: IconRuler,
  eye: IconEye, eyeOff: IconEyeOff, warning: IconWarning, info: IconInfo, error: IconError, search: IconSearch,
  file: IconFile, image: IconImage, menu: IconMenu, settings: IconSettings, logout: IconLogout, help: IconHelp,
  cursor: IconCursor, move: IconMove,
} as const;
