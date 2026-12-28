import type { ReactNode } from 'react';
import type { EngineOut } from '@/api/types';
import { Toaster, TooltipProvider } from '@/components/ui';
import { EngineDrawer } from '@/features/engines/EngineDrawer';
import { CloseConfirmDialog } from './CloseConfirmDialog';
import { SidebarNav } from './SidebarNav';
import { StatusBar } from './StatusBar';
import { TitleBar } from './TitleBar';

export type AppShellProps = {
  children: ReactNode;
  headerCenter?: ReactNode;
  onPickFiles?: () => void;

  // Optional v1.x props retained for seamless backward compatibility
  outputDir?: string;
  outputDirIsDefault?: boolean;
  onChooseNativeOutputDir?: () => Promise<string | null>;
  onUpdateOutputDir?: (path: string | null) => Promise<{ ok: boolean; error?: string }>;
  engines?: readonly EngineOut[];
  enginesLoading?: boolean;
  engineDrawerOpen?: boolean;
  onEngineDrawerOpenChange?: (open: boolean) => void;
  onRescanEngines?: () => void;
  windowControls?: {
    minimize(): void;
    toggleMaximize(): void;
    close(): void;
    requestClose?: () => void;
    available: boolean;
  };
  onLogoClick?: () => void;
};

export function AppShell({
  children,
  headerCenter,
  engines,
  enginesLoading,
  engineDrawerOpen,
  onEngineDrawerOpenChange,
  onRescanEngines,
  windowControls,
  onLogoClick,
}: AppShellProps) {
  return (
    <TooltipProvider>
      <div className="h-full w-full flex flex-col overflow-hidden eb-noise-surface text-eb-text-1">
        <TitleBar
          headerCenter={headerCenter}
          windowControls={windowControls}
          onLogoClick={onLogoClick}
        />

        <div className="flex-1 min-h-0 flex overflow-hidden">
          <SidebarNav />
          <main className="relative flex-1 min-w-0 min-h-0 overflow-hidden eb-panel-pad flex flex-col">
            {children}
          </main>
        </div>

        <StatusBar
          engines={engines}
          scanning={enginesLoading}
          onOpenEngines={
            onEngineDrawerOpenChange ? () => onEngineDrawerOpenChange(true) : undefined
          }
        />

        <CloseConfirmDialog />

        {typeof engineDrawerOpen === 'boolean' &&
        onEngineDrawerOpenChange &&
        engines &&
        onRescanEngines ? (
          <EngineDrawer
            open={engineDrawerOpen}
            onOpenChange={onEngineDrawerOpenChange}
            engines={engines}
            loading={Boolean(enginesLoading)}
            onRescan={onRescanEngines}
          />
        ) : null}

        <Toaster />
      </div>
    </TooltipProvider>
  );
}
