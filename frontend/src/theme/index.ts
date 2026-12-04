import { createTheme } from '@mui/material/styles'
import Fade from '@mui/material/Fade'

const theme = createTheme({
  palette: {
    primary: {
      main: '#6550BD',
      light: '#8B7AD6',
      dark: '#4E3D9E',
      contrastText: '#ffffff',
    },
    secondary: {
      main: '#F05D92',
      light: '#F9A8C7',
      dark: '#D93672',
      contrastText: '#ffffff',
    },
    background: {
      default: '#E9EEFA',
      paper: '#ffffff',
    },
    text: {
      primary: '#1E1B4B',
      secondary: '#6B7280',
    },
    error: { main: '#EF4444' },
    warning: { main: '#F59E0B' },
    success: { main: '#10B981' },
    info: { main: '#4F46E5' },
  },
  typography: {
    fontFamily: '"Manrope", "Inter", "Segoe UI", sans-serif',
    fontWeightRegular: 400,
    fontWeightMedium: 500,
    fontWeightBold: 600,
    h1: { fontWeight: 600, color: '#1E1B4B', letterSpacing: '-0.035em', '@media (max-width:600px)': { fontSize: '2.2rem', lineHeight: 1.08 } },
    h2: { fontWeight: 600, color: '#1E1B4B', letterSpacing: '-0.03em', '@media (max-width:600px)': { fontSize: '1.9rem', lineHeight: 1.12 } },
    h3: { fontWeight: 600, color: '#1E1B4B', letterSpacing: '-0.025em', '@media (max-width:600px)': { fontSize: '1.65rem', lineHeight: 1.15 } },
    h4: { fontWeight: 600, color: '#1E1B4B', letterSpacing: '-0.02em', '@media (max-width:600px)': { fontSize: '1.4rem', lineHeight: 1.2 } },
    h5: { fontWeight: 600, color: '#1E1B4B', letterSpacing: '-0.015em', '@media (max-width:600px)': { fontSize: '1.2rem', lineHeight: 1.25 } },
    h6: { fontWeight: 600, color: '#1E1B4B', letterSpacing: '-0.01em', '@media (max-width:600px)': { fontSize: '1.05rem', lineHeight: 1.3 } },
    subtitle1: { color: '#6B7280', fontWeight: 500 },
    subtitle2: { color: '#6B7280', fontWeight: 500 },
    body1: { color: '#374151' },
    body2: { color: '#6B7280' },
    button: { textTransform: 'none', fontWeight: 600, letterSpacing: 0 },
  },
  shape: {
    borderRadius: 18,
  },
  shadows: [
    'none',
    '0 1px 2px rgba(16,24,40,0.05)',
    '0 2px 6px rgba(16,24,40,0.06)',
    '0 4px 12px rgba(16,24,40,0.07)',
    '0 8px 20px rgba(16,24,40,0.08)',
    '0 12px 28px rgba(16,24,40,0.10)',
    ...Array(19).fill('none'),
  ] as any,
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        body: {
          backgroundColor: '#E9EEFA',
          color: '#1E1B4B',
          WebkitFontSmoothing: 'antialiased',
          MozOsxFontSmoothing: 'grayscale',
          textRendering: 'optimizeLegibility',
        },
        '::selection': {
          backgroundColor: 'rgba(101,80,189,0.18)',
          color: '#1E1B4B',
        },
        ':focus-visible': {
          outline: '3px solid rgba(101,80,189,0.35)',
          outlineOffset: 2,
        },
      },
    },
    MuiButton: {
      defaultProps: {
        disableElevation: true,
      },
      styleOverrides: {
        root: {
          borderRadius: 10,
          textTransform: 'none',
          fontWeight: 600,
          padding: '10px 20px',
          fontSize: '0.875rem',
          transition: 'background-color 0.16s ease, border-color 0.16s ease, transform 0.12s ease',
          minHeight: 42,
          '@media (max-width:600px)': {
            minHeight: 40,
            padding: '9px 14px',
            fontSize: '0.8125rem',
          },
          // A press, not a lift: the button answers the click without moving on hover.
          '&:active': {
            transform: 'scale(0.98)',
          },
        },
        contained: {
          boxShadow: 'none',
          '&:hover': { boxShadow: 'none' },
        },
        outlined: {
          borderWidth: '1px',
          borderColor: 'rgba(101,80,189,0.4)',
          backgroundColor: '#fff',
          '&:hover': {
            borderWidth: '1px',
            backgroundColor: 'rgba(101,80,189,0.05)',
          },
        },
        text: {
          '&:hover': {
            backgroundColor: 'rgba(101,80,189,0.07)',
          },
        },
      },
    },
    MuiCard: {
      styleOverrides: {
        root: {
          borderRadius: 16,
          boxShadow: 'none',
          border: '1px solid #EAECF0',
          backgroundImage: 'none',
          minWidth: 0,
          '@media (max-width:600px)': {
            borderRadius: 18,
          },
        },
      },
    },
    MuiIconButton: {
      styleOverrides: {
        root: {
          borderRadius: 10,
          transition: 'background-color 0.16s ease, transform 0.12s ease',
          '&:active': {
            transform: 'scale(0.96)',
          },
        },
      },
    },
    MuiTextField: {
      defaultProps: {
        variant: 'outlined',
      },
      styleOverrides: {
        root: {
          '& .MuiOutlinedInput-root': {
            borderRadius: 10,
            backgroundColor: '#fff',
            transition: 'border-color 0.16s ease',
            '&:hover .MuiOutlinedInput-notchedOutline': {
              borderColor: '#98A2B3',
            },
            '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
              borderColor: '#6550BD',
              borderWidth: '2px',
            },
          },
        },
      },
    },
    MuiInputLabel: {
      styleOverrides: {
        root: {
          color: '#64748B',
          fontWeight: 500,
          '&.Mui-focused': {
            color: '#4E3D9E',
          },
        },
      },
    },
    MuiSelect: {
      styleOverrides: {
        outlined: {
          borderRadius: 12,
        },
      },
    },
    MuiMenu: {
      styleOverrides: {
        paper: {
          borderRadius: 12,
          border: '1px solid #EAECF0',
          boxShadow: '0 12px 28px rgba(16,24,40,0.12)',
          padding: 6,
          maxWidth: 'calc(100vw - 16px)',
        },
      },
    },
    MuiMenuItem: {
      styleOverrides: {
        root: {
          borderRadius: 8,
          margin: '2px 4px',
          minHeight: 40,
          fontWeight: 500,
          '&.Mui-selected': {
            backgroundColor: 'rgba(101,80,189,0.10)',
            color: '#4E3D9E',
          },
          '&.Mui-selected:hover': {
            backgroundColor: 'rgba(101,80,189,0.16)',
          },
        },
      },
    },
    MuiTabs: {
      styleOverrides: {
        root: {
          minHeight: 58,
          maxWidth: '100%',
          '@media (max-width:600px)': {
            minHeight: 48,
          },
        },
        scroller: {
          WebkitOverflowScrolling: 'touch',
        },
        indicator: {
          height: 2,
          borderRadius: '2px 2px 0 0',
          backgroundColor: '#6550BD',
        },
      },
    },
    MuiTab: {
      styleOverrides: {
        root: {
          minHeight: 58,
          textTransform: 'none',
          fontWeight: 500,
          color: '#667085',
          '@media (max-width:600px)': {
            minHeight: 48,
            minWidth: 96,
            padding: '10px 14px',
            fontSize: '0.8125rem',
          },
          '&.Mui-selected': {
            color: '#4E3D9E',
            fontWeight: 600,
          },
        },
      },
    },
    MuiTableHead: {
      styleOverrides: {
        root: {
          '& .MuiTableCell-head': {
            backgroundColor: '#F9FAFB',
            color: '#475467',
            fontWeight: 600,
            fontSize: '0.8125rem',
            textTransform: 'none',
            letterSpacing: 0,
            borderBottom: '1px solid #EAECF0',
          },
        },
      },
    },
    // Every pager in the app sits in the centre, in the accent purple.
    MuiTablePagination: {
      styleOverrides: {
        toolbar: {
          justifyContent: 'center',
          flexWrap: 'wrap',
          rowGap: 4,
          // MUI pads it 24px left and 2px right (inside a breakpoint rule); even sides keep it truly centred.
          '&&': { paddingLeft: 8, paddingRight: 8 },
        },
        spacer: { display: 'none' },
        displayedRows: { color: '#475467', fontWeight: 500, fontVariantNumeric: 'tabular-nums' },
        selectIcon: { color: '#6550BD' },
        actions: {
          '& .MuiIconButton-root': { color: '#6550BD' },
          '& .MuiIconButton-root.Mui-disabled': { color: '#D0D5DD' },
        },
      },
    },
    MuiPagination: {
      styleOverrides: {
        ul: { justifyContent: 'center' },
      },
    },
    MuiPaginationItem: {
      styleOverrides: {
        root: {
          '&.Mui-selected': {
            backgroundColor: '#6550BD',
            color: '#fff',
            '&:hover': { backgroundColor: '#4E3D9E' },
          },
        },
      },
    },
    MuiTableRow: {
      styleOverrides: {
        root: {
          '&:hover': {
            backgroundColor: '#F9FAFB',
          },
          '&:last-child td': {
            borderBottom: 0,
          },
        },
      },
    },
    MuiTableCell: {
      styleOverrides: {
        root: {
          borderBottom: '1px solid #F3F4F6',
          padding: '12px 16px',
          '@media (max-width:600px)': {
            padding: '10px 12px',
          },
        },
      },
    },
    MuiTableContainer: {
      styleOverrides: {
        root: {
          width: '100%',
          maxWidth: '100%',
          overflowX: 'auto',
          WebkitOverflowScrolling: 'touch',
        },
      },
    },
    MuiChip: {
      styleOverrides: {
        root: {
          borderRadius: 8,
          fontWeight: 600,
          fontSize: '0.75rem',
        },
      },
    },
    MuiDialog: {
      // Presentation only: opacity stays compositor-friendly even for large,
      // data-heavy dialogs. Any dialog can still override this per-instance.
      defaultProps: {
        TransitionComponent: Fade,
        transitionDuration: { enter: 180, exit: 140 },
      },
      styleOverrides: {
        paper: {
          borderRadius: 16,
          boxShadow: '0 20px 48px rgba(16,24,40,0.18)',
          border: '1px solid #EAECF0',
          backgroundImage: 'none',
          maxWidth: 'calc(100vw - 24px)',
          '@media (max-width:600px)': {
            width: 'calc(100vw - 16px)',
            maxWidth: 'calc(100vw - 16px)',
            maxHeight: 'calc(100dvh - 16px)',
            margin: 8,
            borderRadius: 18,
          },
        },
      },
    },
    MuiDialogTitle: {
      styleOverrides: {
        root: {
          color: '#1E1B4B',
          fontWeight: 600,
          padding: '20px 24px 16px',
          '@media (max-width:600px)': {
            padding: '18px 16px 14px',
          },
        },
      },
    },
    MuiDialogContent: {
      styleOverrides: {
        root: {
          padding: '24px',
          '@media (max-width:600px)': {
            padding: '16px',
          },
        },
      },
    },
    MuiDialogActions: {
      styleOverrides: {
        root: {
          padding: '16px 24px 20px',
          gap: 8,
          borderTop: '1px solid #EAECF0',
          flexWrap: 'wrap',
          '@media (max-width:600px)': {
            padding: '12px 16px 16px',
            gap: 8,
          },
        },
      },
    },
    MuiLinearProgress: {
      styleOverrides: {
        root: {
          borderRadius: 8,
          height: 6,
          backgroundColor: '#EAECF0',
        },
        bar: {
          borderRadius: 8,
        },
      },
    },
    MuiTooltip: {
      defaultProps: {
        // Prevent tooltips from lingering/"sticking" when their anchor unmounts
        // during a data refetch or navigation: dismiss the moment the pointer
        // leaves the anchor, and drop the fade transition that can strand a
        // half-shown tooltip on screen.
        disableInteractive: true,
        enterDelay: 300,
        enterNextDelay: 300,
        TransitionProps: { timeout: 0 },
      },
      styleOverrides: {
        tooltip: {
          borderRadius: 8,
          backgroundColor: '#1E1B4B',
          fontSize: '0.75rem',
        },
      },
    },
    MuiPaper: {
      styleOverrides: {
        root: {
          borderRadius: 16,
          backgroundImage: 'none',
          minWidth: 0,
          '@media (max-width:600px)': {
            borderRadius: 12,
          },
        },
      },
    },
    MuiInputBase: {
      styleOverrides: {
        root: {
          fontSize: '0.875rem',
        },
      },
    },
  },
})

export default theme
