import { useQuery } from '@tanstack/react-query'
import { fetchFacility } from '@/api/facilities'

/** Whether the chosen customer facility is tax exempt, for a price preview. The server decides what is charged. */
export const useFacilityTaxExempt = (facilityId: number | null | undefined, enabled: boolean): boolean => {
  const { data } = useQuery({
    queryKey: ['facility-tax-exempt', facilityId],
    queryFn: () => fetchFacility(Number(facilityId)),
    enabled: enabled && Boolean(facilityId),
    // Read again each time a form opens: the setting may just have been changed.
    staleTime: 0,
  })
  return Boolean(facilityId && data?.tax_exemption)
}
