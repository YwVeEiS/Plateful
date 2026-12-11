package app.plateful;

/**
 * The home screen widget's rules without Android classes (so they can be tried on a plain JVM): which printers come
 * first, how many fit, texts for state and remaining time.
 */
final class WidgetModel {
    private WidgetModel() {}

    /** Roomy row (preview, bar, detail line) and compact row (name and bar), in dp incl. spacing */
    static final int ROW_LARGE_DP = 50, ROW_SMALL_DP = 30, HEADER_DP = 20, PADDING_DP = 16;
    /** From this height the header (title, time) fits, from this width the preview next to a row */
    static final int HEADER_FROM_DP = 110, THUMB_FROM_DP = 200, WIDE_FROM_DP = 250;
    static final int MAX_ROWS = 4;

    static boolean busy(String status) {
        return "printing".equals(status) || "paused".equals(status) || "preparing".equals(status);
    }

    /** Printers worth a row: running ones, and finished or failed ones (the plate wants clearing) */
    static boolean shown(String status) {
        return busy(status) || "finished".equals(status) || "error".equals(status);
    }

    /** Order of the rows: running first, then problems, then finished */
    static int rank(String status) {
        switch (status == null ? "" : status) {
            case "printing": return 0;
            case "preparing": return 1;
            case "paused": return 2;
            case "error": return 3;
            case "finished": return 4;
            default: return 5;
        }
    }

    /** How the widget is laid out for its size in dp and the number of rows it should show */
    static final class Layout {
        final boolean header, large, thumbs, wide;
        final int rows;

        Layout(boolean header, boolean large, boolean thumbs, boolean wide, int rows) {
            this.header = header;
            this.large = large;
            this.thumbs = thumbs;
            this.wide = wide;
            this.rows = rows;
        }
    }

    static Layout layout(int widthDp, int heightDp, int wanted) {
        boolean header = heightDp >= HEADER_FROM_DP;
        int avail = heightDp - PADDING_DP - (header ? HEADER_DP : 0);
        int large = Math.max(1, avail / ROW_LARGE_DP);
        int small = Math.max(1, avail / ROW_SMALL_DP);
        int n = Math.min(Math.max(wanted, 1), MAX_ROWS);
        boolean useLarge = n <= large;
        int rows = Math.min(n, useLarge ? large : small);
        return new Layout(header, useLarge, useLarge && widthDp >= THUMB_FROM_DP, widthDp >= WIDE_FROM_DP, rows);
    }

    /** "1 h 20 min", "5 min", "< 1 min"; null for unknown */
    static String duration(long seconds) {
        if (seconds <= 0) return null;
        if (seconds < 60) return "< 1 min";
        long h = seconds / 3600, m = seconds % 3600 / 60;
        return h > 0 ? h + " h " + m + " min" : m + " min";
    }

    static String remaining(long seconds, boolean de) {
        String d = duration(seconds);
        if (d == null) return null;
        return de ? "noch " + d : d + " left";
    }

    static String percent(double progress) {
        return progress < 0 ? "" : Math.round(progress * 100) + " %";
    }

    static String status(String status, boolean de) {
        switch (status == null ? "" : status) {
            case "printing": return de ? "druckt" : "printing";
            case "preparing": return de ? "bereitet vor" : "preparing";
            case "paused": return de ? "pausiert" : "paused";
            case "finished": return de ? "fertig" : "finished";
            case "error": return de ? "Fehler" : "error";
            case "idle": return de ? "frei" : "idle";
            default: return "offline";
        }
    }

    /** Text right of the name: "42 %" while printing, otherwise the state; wide compact rows add the time */
    static String side(String status, double progress, long remaining, boolean de, boolean large, boolean wide) {
        if ("printing".equals(status) && progress >= 0) {
            String r = !large && wide ? duration(remaining) : null;
            return percent(progress) + (r != null ? " · " + r : "");
        }
        if (large && ("paused".equals(status) || "preparing".equals(status)) && progress >= 0) return percent(progress);
        return status(status, de);
    }

    /** Line under the bar of a roomy row: "noch 1 h 20 min · Clip", "pausiert · Clip", "fertig · Clip" */
    static String detail(String status, long remaining, String job, boolean de) {
        String first;
        if ("printing".equals(status)) first = remaining(remaining, de);
        else first = status(status, de);
        if (first == null) return job == null ? "" : job;
        return job == null || job.isEmpty() ? first : first + " · " + job;
    }

    /** "Stand 14:32" / "As of 14:32" */
    static String asOf(String hhmm, boolean de) {
        return (de ? "Stand " : "As of ") + hhmm;
    }
}
