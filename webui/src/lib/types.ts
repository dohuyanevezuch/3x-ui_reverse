export interface NativeDialog {
  id: string;
  cmd: string;
  title?: string;
  text?: string;
  default?: string;
  value?: string;
  password?: boolean;
  items?: string[];
  yes?: string;
  no?: string;
  cancel?: string;
  ok?: string;
  defaultno?: boolean;
  phases?: string[];
  states?: string[];
  pct?: number;
  status?: string;
  copy?: string[][];
}
export interface Session {
  id: string;
  state: string;
  dialog: NativeDialog | null;
  output: string;
  error?: string;
  returncode?: number;
}
export interface Policy {
  preset: string;
  services: string[];
  direct_services: string[];
  categories: string[];
  domains: string[];
  ips: string[];
  direct_domains: string[];
  direct_ips: string[];
  platform: string;
}
export interface PolicyResponse {
  scope: string;
  target: string;
  policy: Policy | null;
  resolved: Policy;
  source: { scope: string; target: string };
}
export interface Catalog {
  presets: {
    id: string;
    label: string;
    description: string;
    dangerous?: boolean;
  }[];
  services: {
    id: string;
    name: string;
    category: string;
    domains: string[];
    ips: string[];
    android_packages: string[];
    process_names: string[];
  }[];
  categories: {
    id: string;
    label: string;
    description: string;
    source?: string;
  }[];
  clients: {
    id: string;
    name: string;
    platforms: string[];
    capabilities: unknown;
    limitations: unknown;
  }[];
}
export interface Entity {
  id?: string | number;
  email?: string;
  name?: string;
  group?: string;
  subId?: string;
  enable?: boolean;
  members?: number;
  clientCount?: number;
  remark?: string;
  port?: number;
  protocol?: string;
  totalGB?: number;
  up?: number;
  down?: number;
  traffic?: { up?: number; down?: number };
  state?: string;
  online?: boolean;
  inboundIds?: number[];
  expiryTime?: number;
  [key: string]: unknown;
}
export interface Entities {
  users: Entity[];
  groups: Entity[];
  inbounds: Entity[];
  error?: string;
}
export interface Overview {
  users: number;
  groups: number;
  inbounds: number;
  stats: unknown;
  policy: Policy;
  catalog_status: Record<string, unknown>;
  active_session: string | null;
}
