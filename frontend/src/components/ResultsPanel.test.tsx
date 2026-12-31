import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import type { SessionJob } from '../types';
import { ResultsPanel } from './ResultsPanel';

function makeJob(overrides: Partial<SessionJob> = {}): SessionJob {
  return {
    id: 'job-abc123',
    title: 'Biology Cells',
    createdAt: '2026-12-31T10:00:00.000Z',
    status: 'ready',
    chunkMinutes: 10,
    pattern: '{name}_{index:03d}',
    source: {
      filename: 'lecture.mp3',
      size_bytes: 204800,
      duration_seconds: 130,
    },
    chunks: [
      {
        index: 1,
        filename: 'Biology Cells_001.mp3',
        start_seconds: 0,
        end_seconds: 120,
        duration_seconds: 120,
        size_bytes: 100000,
        audio_url: '/api/jobs/job-abc123/chunks/1',
        download_url: '/api/jobs/job-abc123/chunks/1?download=1',
      },
      {
        index: 2,
        filename: 'Biology Cells_002.mp3',
        start_seconds: 120,
        end_seconds: 130,
        duration_seconds: 10,
        size_bytes: 2000,
        audio_url: '/api/jobs/job-abc123/chunks/2',
        download_url: '/api/jobs/job-abc123/chunks/2?download=1',
      },
    ],
    zipUrl: '/api/jobs/job-abc123/download.zip',
    error: null,
    ...overrides,
  };
}

function renderResults(overrides: Partial<SessionJob> = {}, selected = new Set<number>()) {
  const props = {
    job: makeJob(overrides),
    selected,
    onToggle: vi.fn(),
    onToggleAll: vi.fn(),
    onDownloadSelected: vi.fn(),
    onDownloadAll: vi.fn(),
    onRemove: vi.fn(),
  };
  return { ...render(<ResultsPanel {...props} />), props };
}

describe('ResultsPanel', () => {
  it('renders ready job rows with filenames, ranges, sizes, and download links', () => {
    renderResults();

    expect(screen.getByText('Biology Cells_001.mp3')).toBeInTheDocument();
    expect(screen.getByText('Biology Cells_002.mp3')).toBeInTheDocument();
    expect(screen.getByText(/0:00\s*[–-]\s*2:00/)).toBeInTheDocument();
    expect(screen.getByText('97.7 KB')).toBeInTheDocument();
    expect(screen.getByText('2 KB')).toBeInTheDocument();

    const audioPlayers = screen.getAllByRole('group').flatMap((row) =>
      Array.from(row.querySelectorAll('audio')),
    );
    expect(audioPlayers).toHaveLength(2);
    expect(audioPlayers[0]).toHaveAttribute('controls');
    expect(audioPlayers[0]).toHaveAttribute('preload', 'none');
    expect(audioPlayers[0]?.getAttribute('src')).toMatch(
      /\/api\/jobs\/job-abc123\/chunks\/1$/,
    );

    const links = screen.getAllByRole('link', { name: /download/i });
    expect(links.length).toBeGreaterThanOrEqual(2);
    expect(links[0]?.getAttribute('href')).toContain('download=1');
  });

  it('calls toggle callbacks for row and select-all checkboxes', async () => {
    const user = userEvent.setup();
    const { props } = renderResults();

    const rowCheckboxes = screen.getAllByRole('checkbox', {
      name: /select Biology Cells_001.mp3/i,
    });
    await user.click(rowCheckboxes[0]!);
    expect(props.onToggle).toHaveBeenCalledWith(1);

    await user.click(screen.getByRole('checkbox', { name: /select all/i }));
    expect(props.onToggleAll).toHaveBeenCalled();
  });

  it('disables download selected without a selection and enables it with one', async () => {
    const user = userEvent.setup();
    const { props, rerender } = renderResults({}, new Set<number>());

    const selectedButton = screen.getByRole('button', {
      name: /download selected/i,
    });
    expect(selectedButton).toBeDisabled();
    await user.click(selectedButton);
    expect(props.onDownloadSelected).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: /download all/i }));
    expect(props.onDownloadAll).toHaveBeenCalled();

    const nextProps = {
      ...props,
      job: makeJob(),
      selected: new Set([1]),
    };
    rerender(<ResultsPanel {...nextProps} />);
    expect(
      screen.getByRole('button', { name: /download selected/i }),
    ).toBeEnabled();
    await user.click(
      screen.getByRole('button', { name: /download selected/i }),
    );
    expect(props.onDownloadSelected).toHaveBeenCalled();
  });

  it('calls onRemove from the remove button', async () => {
    const user = userEvent.setup();
    const { props } = renderResults();
    await user.click(screen.getByRole('button', { name: /remove/i }));
    expect(props.onRemove).toHaveBeenCalled();
  });

  it('shows the expired state with upload-again copy and no audio elements', () => {
    const { container } = renderResults({ status: 'expired' });
    expect(screen.getAllByText(/expired/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/upload.*again/i)).toBeInTheDocument();
    expect(container.querySelectorAll('audio')).toHaveLength(0);
  });

  it('shows the failed state error and upload-again copy', () => {
    renderResults({
      status: 'failed',
      error: 'ffmpeg could not read this file.',
      chunks: [],
    });
    expect(
      screen.getByText('ffmpeg could not read this file.'),
    ).toBeInTheDocument();
    expect(screen.getByText(/upload.*again/i)).toBeInTheDocument();
  });

  it('shows progress copy while queued or processing', () => {
    renderResults({ status: 'processing', chunks: [] });
    expect(screen.getByRole('status')).toHaveTextContent(/processing/i);
  });
});
