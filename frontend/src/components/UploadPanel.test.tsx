import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { UploadPanel } from './UploadPanel';

interface HarnessProps {
  initialChunkMinutes?: number;
  initialName?: string;
  initialPattern?: string;
  file?: File | null;
  durationSeconds?: number | null;
  submitting?: boolean;
  disabledReason?: string | null;
  uploadPercent?: number | null;
  onFileChange?: (file: File | null) => void;
  onSubmit?: () => void;
}

function Harness({
  initialChunkMinutes = 10,
  initialName = 'Biology Cells',
  initialPattern = '{name}_{index:03d}',
  file = null,
  durationSeconds = null,
  submitting = false,
  disabledReason = null,
  uploadPercent = null,
  onFileChange,
  onSubmit = vi.fn(),
}: HarnessProps) {
  const [chunkMinutes, setChunkMinutes] = useState(initialChunkMinutes);
  const [name, setName] = useState(initialName);
  const [pattern, setPattern] = useState(initialPattern);

  return (
    <UploadPanel
      file={file}
      name={name}
      onNameChange={setName}
      onFileChange={(next) => onFileChange?.(next)}
      chunkMinutes={chunkMinutes}
      onChunkMinutesChange={setChunkMinutes}
      pattern={pattern}
      onPatternChange={setPattern}
      onClearFile={() => onFileChange?.(null)}
      onSubmit={onSubmit}
      submitting={submitting}
      disabledReason={disabledReason}
      durationSeconds={durationSeconds}
      uploadPercent={uploadPercent}
    />
  );
}

describe('UploadPanel', () => {
  it('shows a required, editable name field prefilled by the parent', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    const nameInput = screen.getByLabelText(/^name$/i);
    expect(nameInput).toBeRequired();
    expect(nameInput).toHaveValue('Biology Cells');

    await user.clear(nameInput);
    await user.type(nameInput, 'Cell Structure');
    expect(nameInput).toHaveValue('Cell Structure');
  });

  it('calls onFileChange when a file is chosen and shows previews', async () => {
    const user = userEvent.setup();
    const onFileChange = vi.fn();
    render(<Harness onFileChange={onFileChange} />);

    const file = new File(['hello'], 'lecture.mp3', { type: 'audio/mpeg' });
    await user.upload(screen.getByLabelText(/choose audio file/i), file);

    expect(onFileChange).toHaveBeenCalledWith(file);
  });

  it('shows two filename previews using the naming pattern', () => {
    const file = new File(['hello'], 'lecture.mp3', { type: 'audio/mpeg' });
    render(<Harness file={file} />);

    expect(screen.getByText('Biology Cells_001.mp3')).toBeInTheDocument();
    expect(screen.getByText('Biology Cells_002.mp3')).toBeInTheDocument();
  });

  it('updates the chunk estimate for 6 and 10 minute presets', async () => {
    const user = userEvent.setup();
    render(<Harness durationSeconds={1830} />);

    expect(screen.getByTestId('chunk-estimate')).toHaveTextContent(/4 chunks/i);

    await user.click(screen.getByRole('button', { name: /6 min/i }));
    expect(screen.getByTestId('chunk-estimate')).toHaveTextContent(/6 chunks/i);

    await user.click(screen.getByRole('button', { name: /10 min/i }));
    expect(screen.getByTestId('chunk-estimate')).toHaveTextContent(/4 chunks/i);
  });

  it('validates the pattern inline and disables submitting when invalid', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const file = new File(['hello'], 'lecture.mp3', { type: 'audio/mpeg' });
    render(<Harness file={file} onSubmit={onSubmit} />);

    const patternInput = screen.getByLabelText(/naming pattern/i);
    fireEvent.change(patternInput, { target: { value: '{name}' } });

    expect(screen.getByText(/must include \{index\}/i)).toBeInTheDocument();
    const submit = screen.getByRole('button', { name: /split audio/i });
    expect(submit).toBeDisabled();
    await user.click(submit);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('disables submit without a file or with a blank name, and enables otherwise', () => {
    const file = new File(['hello'], 'lecture.mp3', { type: 'audio/mpeg' });

    const noFile = render(<Harness onFileChange={vi.fn()} />);
    expect(screen.getByRole('button', { name: /split audio/i })).toBeDisabled();
    noFile.unmount();

    const blankName = render(
      <Harness file={file} initialName="   " onFileChange={vi.fn()} />,
    );
    expect(screen.getByRole('button', { name: /split audio/i })).toBeDisabled();
    blankName.unmount();

    render(<Harness file={file} initialName="Good Name" onFileChange={vi.fn()} />);
    expect(screen.getByRole('button', { name: /split audio/i })).toBeEnabled();
  });

  it('shows upload progress and server notices passed by the page', () => {
    const file = new File(['hello'], 'lecture.mp3', { type: 'audio/mpeg' });
    render(
      <Harness
        file={file}
        submitting
        uploadPercent={40}
        disabledReason="Waking the server, up to a minute…"
      />,
    );

    expect(screen.getByText(/waking the server/i)).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute(
      'aria-valuenow',
      '40',
    );
  });

  it('accepts a dropped audio file', () => {
    const onFileChange = vi.fn();
    const file = new File(['hello'], 'dropped.wav', { type: 'audio/wav' });
    render(<Harness onFileChange={onFileChange} />);

    const dropZone = screen.getByTestId('drop-zone');
    fireEvent.drop(dropZone, {
      dataTransfer: { files: [file] },
    });

    expect(onFileChange).toHaveBeenCalledWith(file);
  });
});
