/**
 * What a customer sees through a service or inspection quotation's link,
 * without signing in: the quotation, to print or download as a PDF. Nothing else.
 */
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Box, Button, Card, CircularProgress, Typography } from '@mui/material'
import DownloadOutlinedIcon from '@mui/icons-material/DownloadOutlined'
import PrintIcon from '@mui/icons-material/Print'
import { toast } from 'react-toastify'
import { fetchPublicCustomerQuotation } from '@/api/customerQuotations'
import ServiceInvoiceFrame from '@/components/Billing/ServiceInvoiceFrame'
import { downloadQuotationPdf, quotationHtml } from '@/utils/customerQuotationDocument'
import { printHtmlDocument } from '@/utils/printHtmlDocument'

const Notice = ({ children }: { children: React.ReactNode }) => (
  <Box sx={{ height: '100dvh', overflowY: 'auto', display: 'grid', placeItems: 'center', bgcolor: '#F1F5F9', p: 2 }}>
    <Card sx={{ p: 4, maxWidth: 480, borderRadius: '18px', textAlign: 'center' }}>{children}</Card>
  </Box>
)

const money = (amount: string) => `$${Number(amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

const PublicQuotation = () => {
  const { token = '' } = useParams()
  const [downloading, setDownloading] = useState(false)
  const quotationQ = useQuery({
    queryKey: ['public-customer-quotation', token],
    queryFn: () => fetchPublicCustomerQuotation(token),
    retry: false,
  })

  if (quotationQ.isLoading) return <Notice><CircularProgress /></Notice>
  if (quotationQ.isError || !quotationQ.data) {
    const detail = (quotationQ.error as any)?.response?.data?.detail
    return (
      <Notice>
        <Typography sx={{ fontWeight: 600, fontSize: 18, mb: 1 }}>This quotation is not available</Typography>
        <Typography sx={{ color: '#475569' }}>{typeof detail === 'string' ? detail : 'Please check the link, or ask for a new one.'}</Typography>
      </Notice>
    )
  }

  const quotation = quotationQ.data
  const html = quotationHtml(quotation)
  const title = `Quotation ${quotation.quotation_number}`
  const download = async () => {
    setDownloading(true)
    try {
      await downloadQuotationPdf(quotation)
    } catch {
      toast.error('The PDF could not be made. Use Print and save as PDF instead.')
    } finally {
      setDownloading(false)
    }
  }

  return (
    // The app's body does not scroll, so this page scrolls itself.
    <Box sx={{ height: '100dvh', overflowY: 'auto', WebkitOverflowScrolling: 'touch', bgcolor: '#F1F5F9', p: { xs: 1, sm: 3 } }}>
      <Box sx={{ maxWidth: 960, mx: 'auto', display: 'grid', gap: 2 }}>
        <Card sx={{ p: 2, borderRadius: '16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
          <Box>
            <Typography sx={{ fontWeight: 600 }}>{title}</Typography>
            <Typography sx={{ color: '#475569' }}>Total {money(quotation.total_amount)}</Typography>
          </Box>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <Button startIcon={<PrintIcon />} onClick={() => printHtmlDocument(title, html)} sx={{ fontWeight: 600 }}>Print</Button>
            <Button variant="contained" startIcon={<DownloadOutlinedIcon />} disabled={downloading} onClick={() => void download()}
              sx={{ fontWeight: 600, borderRadius: '12px' }}>
              {downloading ? 'Preparing...' : 'Download PDF'}
            </Button>
          </Box>
        </Card>
        <Card sx={{ borderRadius: '16px', overflow: 'hidden' }}>
          <ServiceInvoiceFrame html={html} title={title} />
        </Card>
      </Box>
    </Box>
  )
}

export default PublicQuotation
