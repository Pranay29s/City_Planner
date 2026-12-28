package com.cityplanner.web;

import java.util.Locale;
import org.springframework.stereotype.Component;

/** Number formats for the templates, used as ${@format.money(x)}. */
@Component("format")
public class Format {
    public String money(double value) {
        return value >= 1_000_000 ? String.format(Locale.US, "$%.1f million", value / 1_000_000) : String.format(Locale.US, "$%,.0f", value);
    }

    public String count(int value) {
        return String.format(Locale.US, "%,d", value);
    }

    public String years(Integer start, Integer finish) {
        return start.equals(finish) ? start.toString() : start + " to " + finish;
    }
}
