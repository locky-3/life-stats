import Foundation

/// Number formatting and chart bounds that never trap. The server accepts any finite JSON
/// number, so a single bad push (for example a sleep aggregate of 1e20 minutes) must render as
/// an odd value, not terminate the app on an `Int` conversion or an endless axis.
public enum Quantity {
    /// Largest magnitude converted to `Int` for display (about 1.9 million years of minutes).
    public static let integerLimit = 1e12
    /// Largest magnitude handed to a chart. Bars above it are drawn at the cap.
    public static let plotLimit = 1e15

    /// "7 h 11 min", "45 min", or a compact hour count for anomalous values.
    public static func minutes(_ amount: Double) -> String {
        guard amount.isFinite else { return "–" }
        let sign = amount < 0 ? "−" : ""
        let magnitude = abs(amount)
        guard magnitude < integerLimit else {
            return sign + (magnitude / 60).formatted(.number.notation(.compactName)) + " h"
        }
        let total = Int(magnitude.rounded())
        let hours = total / 60, minutes = total % 60
        if hours == 0 { return "\(sign)\(minutes) min" }
        return sign + (minutes == 0 ? "\(hours) h" : "\(hours) h \(minutes) min")
    }

    /// Whole number for counts such as steps.
    public static func count(_ amount: Double) -> String {
        guard amount.isFinite else { return "–" }
        guard abs(amount) < integerLimit else { return amount.formatted(.number.notation(.compactName)) }
        return amount.formatted(.number.precision(.fractionLength(0)))
    }

    /// Y-axis label for a duration in minutes.
    public static func durationAxis(_ amount: Double) -> String {
        guard amount.isFinite else { return "" }
        if amount == 0 { return "0" }
        if abs(amount) >= 60 {
            let hours = amount / 60
            return abs(hours) < integerLimit
                ? "\(hours.formatted(.number.precision(.fractionLength(0...1)))) h"
                : "\(hours.formatted(.number.notation(.compactName))) h"
        }
        return "\(Int(amount.rounded(.towardZero))) min"
    }

    /// Tick spacing in minutes for a duration chart, or nil to let the chart choose (very
    /// large or non-finite peaks would otherwise ask for billions of ticks).
    public static func durationTickStep(peak: Double) -> Double? {
        guard peak.isFinite else { return nil }
        let top = max(peak, 1)
        return [15.0, 30, 60, 120, 180, 240, 360, 480, 720].first { top / $0 <= 4 }
    }

    /// A finite value inside the plot limit; non-finite values plot as zero.
    public static func plottable(_ value: Double) -> Double {
        guard value.isFinite else { return 0 }
        return min(max(value, -plotLimit), plotLimit)
    }

    /// Upper end of the y-domain for bars that start at zero: always finite and positive.
    public static func upperBound(_ values: [Double]) -> Double {
        max(values.map(plottable).max() ?? 0, 1)
    }

    /// Lower end of the y-domain: zero unless a (clamped) value is negative.
    public static func lowerBound(_ values: [Double]) -> Double {
        min(values.map(plottable).min() ?? 0, 0)
    }
}
