package com.rokpolar.otter.sidecar.ui

import android.content.Context
import android.util.AttributeSet
import android.view.Gravity
import android.view.View
import android.widget.RadioButton
import android.widget.RadioGroup
import com.rokpolar.otter.sidecar.R

/** Picks one of two or three options, all in sight. */
class ChoiceView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) :
    RadioGroup(context, attrs) {
    private val density = resources.displayMetrics.density

    init {
        // Every option as wide as the longest one, also where the row only wraps its content.
        isMeasureWithLargestChildEnabled = true
        orientation = HORIZONTAL
        setBackgroundResource(R.drawable.bg_choice)
        val padding = (3 * density).toInt()
        setPadding(padding, padding, padding, padding)
    }

    fun <T> show(options: List<Pair<T, String>>, current: T, picked: (T) -> Unit) {
        setOnCheckedChangeListener(null)
        removeAllViews()
        val ids =
            options.associate { (value, title) ->
                val option =
                    RadioButton(context).apply {
                        id = View.generateViewId()
                        text = title
                        buttonDrawable = null
                        gravity = Gravity.CENTER
                        minHeight = (48 * density).toInt()
                        textSize = 16f
                        setTextColor(context.getColorStateList(R.color.choice_text))
                        setBackgroundResource(R.drawable.bg_choice_option)
                        val side = (12 * density).toInt()
                        setPadding(side, 0, side, 0)
                    }
                addView(option, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
                option.id to value
            }
        ids.entries.firstOrNull { it.value == current }?.let { check(it.key) }
        setOnCheckedChangeListener { _, id -> ids[id]?.let(picked) }
    }
}
