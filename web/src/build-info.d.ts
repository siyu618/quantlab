export {};

declare global {
  const __QUANTLAB_BUILD__: {
    schema: string;
    commit: string | null;
    branch: string | null;
    dirty: boolean | null;
    build_timestamp: string;
    build_id: string;
    package_version: string;
    frontend_version: string;
  };
}
