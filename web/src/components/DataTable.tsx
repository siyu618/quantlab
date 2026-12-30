import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from '@tanstack/react-table';
import clsx from 'clsx';
import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react';
import { useMemo, useState, type ReactNode } from 'react';
import { useT } from '../i18n';
import { Skeleton } from './ui';

export interface DataColumn<T> {
  key: string;
  header: ReactNode;
  cell?: (row: T) => ReactNode;
  accessor?: (row: T) => any;
  align?: 'left' | 'right' | 'center';
  sortable?: boolean;
  width?: number | string;
  className?: string;
  headerTitle?: string;
}

interface DataTableProps<T> {
  columns: DataColumn<T>[];
  rows: T[];
  rowKey?: (row: T, index: number) => string;
  onRowClick?: (row: T) => void;
  initialSort?: { key: string; desc: boolean };
  loading?: boolean;
  loadingRows?: number;
  empty?: ReactNode;
  maxHeight?: number | string;
  className?: string;
  dense?: boolean;
  fixed?: boolean;
  footer?: ReactNode;
}

export function DataTable<T extends Record<string, any>>({
  columns, rows, rowKey, onRowClick, initialSort, loading, loadingRows = 8, empty, maxHeight, className, dense = true, fixed = false, footer,
}: DataTableProps<T>) {
  const t = useT();
  const [sorting, setSorting] = useState<SortingState>(initialSort ? [{ id: initialSort.key, desc: initialSort.desc }] : []);

  const tanColumns = useMemo<ColumnDef<T, any>[]>(() => columns.map((c) => ({
    id: c.key,
    header: () => c.header,
    accessorFn: (row: T) => (c.accessor ? c.accessor(row) : row[c.key]),
    cell: (info) => (c.cell ? c.cell(info.row.original) : (info.getValue() ?? '—')),
    enableSorting: c.sortable !== false,
    meta: { align: c.align, width: c.width, className: c.className, headerTitle: c.headerTitle },
  })), [columns]);

  const table = useReactTable({
    data: rows,
    columns: tanColumns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getRowId: rowKey ? (row, idx) => rowKey(row, idx) : undefined,
    autoResetPageIndex: false,
  });

  const alignClass = (a?: string) => (a === 'right' ? 'num' : a === 'center' ? 'text-center' : 'text-left');

  return (
    <div className={clsx('min-w-0', className)}>
      <div className="overflow-auto" style={maxHeight ? { maxHeight } : undefined}>
        <table className={clsx('table-dense w-full border-collapse', dense && 'text-[12.5px]', fixed && 'table-fixed')}>
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((header) => {
                  const col = header.column;
                  const meta = (col.columnDef.meta || {}) as any;
                  const canSort = col.getCanSort();
                  const sorted = col.getIsSorted();
                  return (
                    <th
                      key={header.id}
                      title={meta.headerTitle}
                      style={meta.width ? { width: meta.width, minWidth: meta.width } : undefined}
                      className={clsx(alignClass(meta.align), canSort && 'cursor-pointer select-none hover:text-ink')}
                      onClick={canSort ? col.getToggleSortingHandler() : undefined}
                      aria-sort={sorted === 'asc' ? 'ascending' : sorted === 'desc' ? 'descending' : 'none'}
                    >
                      <span className={clsx('inline-flex items-center gap-1', meta.align === 'right' && 'flex-row-reverse')}>
                        {flexRender(col.columnDef.header, header.getContext())}
                        {canSort && (
                          <span className="text-muted/70">
                            {sorted === 'asc' ? <ArrowUp size={11} /> : sorted === 'desc' ? <ArrowDown size={11} /> : <ArrowUpDown size={11} className="opacity-50" />}
                          </span>
                        )}
                      </span>
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {loading && rows.length === 0 ? (
              Array.from({ length: loadingRows }).map((_, i) => (
                <tr key={`sk-${i}`}>
                  {columns.map((c) => (
                    <td key={c.key}><Skeleton className="h-4 w-full" /></td>
                  ))}
                </tr>
              ))
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="text-center text-muted py-8">
                  {empty ?? t('common.empty')}
                </td>
              </tr>
            ) : (
              table.getRowModel().rows.map((row) => (
                <tr
                  key={row.id}
                  className={clsx(onRowClick && 'cursor-pointer')}
                  onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                  tabIndex={onRowClick ? 0 : undefined}
                  onKeyDown={onRowClick ? (e) => { if (e.key === 'Enter') onRowClick(row.original); } : undefined}
                >
                  {row.getVisibleCells().map((cell) => {
                    const meta = (cell.column.columnDef.meta || {}) as any;
                    return (
                      <td key={cell.id} className={clsx(alignClass(meta.align), meta.className)}>
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    );
                  })}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {footer}
    </div>
  );
}
