import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockApi } from '@/api/mock';
import { createAppStore } from './appStore';

describe('appStore state machine', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('transitions idle -> inspecting -> ready -> converting -> done -> idle', async () => {
    const api = createMockApi({ inspectDelayMs: 20, stepDelayMs: 50 });
    const store = createAppStore(api);

    await store.getState().init();
    expect(store.getState().engines.length).toBeGreaterThan(5);
    expect(store.getState().stage).toBe('idle');

    const inspectPromise = store.getState().inspectFile('C:\\CAD\\turbine_housing_rev04.sldprt');
    expect(store.getState().stage).toBe('inspecting');
    await vi.advanceTimersByTimeAsync(30);
    await inspectPromise;

    expect(store.getState().stage).toBe('ready');
    const glbTarget = store
      .getState()
      .inspection?.targets.find((t) => t.format.id === 'glb' && t.available);
    expect(glbTarget).toBeDefined();
    expect(glbTarget?.route.display_path).toEqual(['sldprt', 'step', 'glb']);
    expect(glbTarget?.route.loss_notes.length).toBeGreaterThan(0);

    await store.getState().startConversion(glbTarget!);
    expect(store.getState().stage).toBe('converting');

    await vi.advanceTimersByTimeAsync(500);
    expect(store.getState().stage).toBe('done');
    expect(store.getState().activeJob?.primary_output).toContain('Desktop');
    expect(store.getState().logs.length).toBeGreaterThan(0);

    store.getState().backToTargets();
    expect(store.getState().stage).toBe('ready');

    store.getState().resetToIdle();
    expect(store.getState().stage).toBe('idle');
    expect(store.getState().inspection).toBeNull();
  });

  it('cancels an active conversion and returns to ready state', async () => {
    const api = createMockApi({ inspectDelayMs: 10, stepDelayMs: 100 });
    const store = createAppStore(api);
    await store.getState().init();

    const p = store.getState().inspectFile('C:\\CAD\\bracket.step');
    await vi.advanceTimersByTimeAsync(20);
    await p;

    const stl = store.getState().inspection?.targets.find((t) => t.format.id === 'stl');
    expect(stl).toBeDefined();

    await store.getState().startConversion(stl!);
    expect(store.getState().stage).toBe('converting');

    await vi.advanceTimersByTimeAsync(120);
    await store.getState().cancelActiveJob();
    expect(store.getState().stage).toBe('ready');
    expect(store.getState().activeJob?.state).toBe('cancelled');
  });

  it('enters error state on unrecognized files and caps logs at 500 lines', async () => {
    const api = createMockApi({ inspectDelayMs: 10, stepDelayMs: 20 });
    const store = createAppStore(api);
    await store.getState().init();

    const p = store.getState().inspectFile('C:\\Temp\\mystery.xyz');
    await vi.advanceTimersByTimeAsync(20);
    await p;
    expect(store.getState().stage).toBe('error');
    expect(store.getState().error?.code).toBe('DETECTION_FAILED');

    // Push 540 log events and confirm ring-buffer cap at 500 lines
    for (let i = 0; i < 540; i += 1) {
      store.getState().handleEvent({
        type: 'job.log',
        ts: Date.now(),
        payload: { job_id: 'j1', level: 'info', message: `line ${i}`, ts: Date.now() },
      });
    }
    expect(store.getState().logs).toHaveLength(500);
    expect(store.getState().logs[0]?.message).toBe('line 40');
    expect(store.getState().logs[499]?.message).toBe('line 539');
  });

  it('supports anytime re-drop replacement from ready/done without clicking back', async () => {
    const api = createMockApi({ inspectDelayMs: 10, stepDelayMs: 30 });
    const store = createAppStore(api);
    await store.getState().init();

    const p1 = store.getState().inspectFile('C:\\CAD\\bracket.step');
    await vi.advanceTimersByTimeAsync(20);
    await p1;
    expect(store.getState().stage).toBe('ready');
    expect(store.getState().inspection?.file_name).toBe('bracket.step');

    // Drag over while ready keeps stage ready and flips isDraggingOver true
    store.getState().setDragging(true);
    expect(store.getState().stage).toBe('ready');
    expect(store.getState().isDraggingOver).toBe(true);

    // Dropping a new file immediately replaces active file
    store.getState().handleEvent({
      type: 'file.dropped',
      ts: Date.now(),
      payload: { paths: ['C:\\Drawings\\gearbox_layout.dxf'] },
    });
    await vi.advanceTimersByTimeAsync(20);
    expect(store.getState().stage).toBe('ready');
    expect(store.getState().isDraggingOver).toBe(false);
    expect(store.getState().inspection?.file_name).toBe('gearbox_layout.dxf');
  });

  it('enters batch mode on 2+ dropped files and runs partial-failure batch smoothly', async () => {
    const api = createMockApi({ inspectDelayMs: 10, stepDelayMs: 40 });
    const createBatchSpy = vi.spyOn(api, 'createBatchJobs');
    const store = createAppStore(api);
    await store.getState().init();

    const p = store.getState().inspectFiles([
      'C:\\CAD\\part_a.step',
      'C:\\CAD\\part_b.step',
      'C:\\CAD\\missing_part.xyz',
    ]);
    await vi.advanceTimersByTimeAsync(30);
    await p;

    expect(store.getState().stage).toBe('ready');
    expect(store.getState().batchPaths).toHaveLength(3);
    expect(store.getState().batchInvalidCount).toBe(1);

    // Customize CAD quality and STL ASCII options before starting batch
    store.getState().setCadQuality('high');
    store.getState().setStlAscii(true);

    const stlTarget = store.getState().inspection?.targets.find((t) => t.format.id === 'stl');
    expect(stlTarget).toBeDefined();

    await store.getState().startConversion(stlTarget!);
    expect(createBatchSpy).toHaveBeenCalledWith({
      source_paths: [
        'C:\\CAD\\part_a.step',
        'C:\\CAD\\part_b.step',
        'C:\\CAD\\missing_part.xyz',
      ],
      target_format: 'stl',
      options: { cad_quality: 'high', stl_ascii: true },
    });
    expect(store.getState().stage).toBe('batch');
    expect(store.getState().batchJobs).toHaveLength(2);
    expect(store.getState().batchErrors).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(400);
    expect(store.getState().batchJobs.every((j) => j.state === 'succeeded')).toBe(true);
    expect(store.getState().batchJobs.every((j) => j.progress === 1)).toBe(true);
  });

  it('passes cad_quality and stl_ascii in options for CAD->STL and omits for non-mesh routes', async () => {
    const api = createMockApi({ inspectDelayMs: 10, stepDelayMs: 20 });
    const createJobSpy = vi.spyOn(api, 'createJob');
    const store = createAppStore(api);
    await store.getState().init();

    // 1. CAD -> STL
    const p1 = store.getState().inspectFile('C:\\CAD\\bracket.step');
    await vi.advanceTimersByTimeAsync(20);
    await p1;
    store.getState().setCadQuality('draft');
    store.getState().setStlAscii(true);
    const stl = store.getState().inspection?.targets.find((t) => t.format.id === 'stl');
    await store.getState().startConversion(stl!);
    expect(createJobSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        target_format: 'stl',
        options: { cad_quality: 'draft', stl_ascii: true },
      }),
    );

    // 2. CAD -> IGES (not mesh/stl) -> empty options
    const iges = store.getState().inspection?.targets.find((t) => t.format.id === 'iges');
    await store.getState().startConversion(iges!);
    expect(createJobSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        target_format: 'iges',
        options: {},
      }),
    );
  });
});

describe('workspace batch selection', () => {
  it.each(['manual', 'auto_with_preset'] as const)('runs only matching new items in %s', async (mode) => {
    const api = createMockApi({ inspectDelayMs: 0 });
    const store = createAppStore(api);
    await store.getState().init();
    await store.getState().addFilesToWorkspace(['pending.step']);
    const preset = store.getState().settings.presets.find((p) => p.target_format === 'stl');
    if (!preset) throw new Error('Missing preset fixture');
    const submit = vi.spyOn(api, 'createMixedBatch');
    const paths = ['new.step', 'experiment.mat'];
    if (mode === 'manual') {
      await store.getState().applyPresetToPaths(preset, paths);
    } else {
      await store.getState().updateSettings({ drop_behavior: mode, auto_preset_id: preset.id });
      await store.getState().addFilesToWorkspace(paths);
    }
    expect(submit.mock.calls[0]?.[0].items.map((i) => i.source_path)).toEqual(['new.step']);
  });

  it('retries only the selected row without starting other ready items', async () => {
    const api = createMockApi({ inspectDelayMs: 0 });
    const store = createAppStore(api);
    await store.getState().init();
    await store.getState().addFilesToWorkspace(['first.step', 'second.step', 'other.step']);
    const items = store.getState().workspaceItems;
    const job = await api.createJob({ source_path: 'first.step', target_format: 'stl' });
    store.setState({ workspaceItems: items.map((item, index) => index === 2 ? item :
      { ...item, job: { ...job, state: 'failed', source_path: item.sourcePath } }) });
    const submit = vi.spyOn(api, 'createMixedBatch');
    await store.getState().retryFailedWorkspaceItems(items[0]?.id);
    expect(submit.mock.calls[0]?.[0].items.map((i) => i.source_path)).toEqual(['first.step']);
  });
});
