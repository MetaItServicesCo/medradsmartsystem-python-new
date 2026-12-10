import { Autocomplete, Box, CircularProgress, TextField, Typography, type SxProps, type Theme } from '@mui/material'

export type SearchableSelectValue = string | number

export interface SearchableSelectOption<T extends SearchableSelectValue = SearchableSelectValue> {
  value: T
  label: string
  secondary?: string
  keywords?: string
  disabled?: boolean
}

interface SearchableSelectProps<T extends SearchableSelectValue = SearchableSelectValue> {
  label: string
  value: T | '' | null
  options: SearchableSelectOption<T>[]
  onChange: (value: T | '') => void
  placeholder?: string
  noOptionsText?: string
  helperText?: string
  required?: boolean
  disabled?: boolean
  loading?: boolean
  allowClear?: boolean
  size?: 'small' | 'medium'
  sx?: SxProps<Theme>
  /**
   * Report what the user is typing, for callers that fetch their options
   * from the server. Leave unset for the ordinary local-filtering case.
   */
  onInputChange?: (text: string) => void
  /**
   * Show the given options as they are. Set this when the server has
   * already done the searching, otherwise the local filter runs on top of
   * the results and hides matches the server deliberately returned.
   */
  serverFiltered?: boolean
  /** Offer 'Add "<typed text>"' when nothing matches it exactly; called with the trimmed text. */
  onCreate?: (text: string) => void
}

// The 'Add "..."' choice, told apart from real options by this mark.
const CREATE = Symbol('create')

const normalize = (value: unknown) => String(value ?? '').trim().toLocaleLowerCase()

const SearchableSelect = <T extends SearchableSelectValue = SearchableSelectValue>({
  label,
  value,
  options,
  onChange,
  placeholder,
  noOptionsText = 'No matching options',
  helperText,
  required = false,
  disabled = false,
  loading = false,
  allowClear = true,
  size = 'small',
  sx,
  onInputChange,
  serverFiltered = false,
  onCreate,
}: SearchableSelectProps<T>) => {
  const selected = options.find(option => String(option.value) === String(value)) || null

  return (
    <Autocomplete
      value={selected}
      options={options}
      size={size}
      fullWidth
      disabled={disabled}
      loading={loading}
      disableClearable={!allowClear}
      autoHighlight
      openOnFocus
      selectOnFocus
      clearOnBlur={false}
      handleHomeEndKeys
      noOptionsText={noOptionsText}
      isOptionEqualToValue={(option, current) => String(option.value) === String(current.value)}
      getOptionDisabled={option => Boolean(option.disabled)}
      getOptionLabel={option => option.label}
      filterOptions={(available, state) => {
        const query = normalize(state.inputValue)
        const shown = serverFiltered || !query ? available : available.filter(option => normalize(
          `${option.label} ${option.secondary || ''} ${option.keywords || ''}`,
        ).includes(query))
        if (!onCreate || !query || options.some(option => normalize(option.label) === query)) return shown
        const text = state.inputValue.trim()
        return [...shown, { value: text as T, label: `Add "${text}"`, [CREATE]: text } as SearchableSelectOption<T>]
      }}
      onChange={(_, option) => {
        const created = (option as any)?.[CREATE]
        if (created) onCreate!(created)
        else onChange(option?.value ?? '')
      }}
      onInputChange={onInputChange
        ? (_, text, reason) => { if (reason === 'input') onInputChange(text) }
        : undefined}
      ListboxProps={{ style: { maxHeight: 320, overflow: 'auto' } }}
      renderOption={(props, option) => (
        <Box component="li" {...props} key={String(option.value)} sx={{ display: 'grid', gap: 0.15 }}>
          <Typography noWrap variant="body2" sx={{ fontWeight: 600, color: '#1E1B4B' }}>
            {option.label}
          </Typography>
          {option.secondary && (
            <Typography noWrap variant="caption" sx={{ color: '#64748B' }}>
              {option.secondary}
            </Typography>
          )}
        </Box>
      )}
      renderInput={params => (
        <TextField
          {...params}
          label={label}
          placeholder={placeholder || `Search ${label.toLocaleLowerCase()}...`}
          required={required}
          helperText={helperText}
          InputProps={{
            ...params.InputProps,
            endAdornment: (
              <>
                {loading && <CircularProgress color="inherit" size={17} />}
                {params.InputProps.endAdornment}
              </>
            ),
          }}
        />
      )}
      sx={sx}
    />
  )
}

export default SearchableSelect
