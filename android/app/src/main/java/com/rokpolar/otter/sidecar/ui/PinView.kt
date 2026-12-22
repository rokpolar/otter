package com.rokpolar.otter.sidecar.ui

import android.content.ClipboardManager
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.text.InputFilter
import android.text.InputType
import android.util.AttributeSet
import android.view.inputmethod.EditorInfo
import android.widget.PopupMenu
import androidx.appcompat.widget.AppCompatEditText
import androidx.core.widget.doAfterTextChanged
import com.rokpolar.otter.sidecar.R

/**
 * Six boxes for the numbers on the computer, sent as soon as the last one is typed. It is a real
 * text field, so the keyboard, screen readers and hardware keys work as usual.
 */
class PinView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) :
    AppCompatEditText(context, attrs) {
    var onComplete: (String) -> Unit = {}
    /** Text pasted by touching and holding: six digits or an `otter-pair:` code. */
    var onPaste: (String) -> Unit = {}

    private val density = resources.displayMetrics.density
    private val box = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }

    init {
        inputType = InputType.TYPE_CLASS_NUMBER
        filters = arrayOf(InputFilter.LengthFilter(LENGTH))
        imeOptions = EditorInfo.IME_ACTION_DONE or EditorInfo.IME_FLAG_NO_EXTRACT_UI
        importantForAutofill = IMPORTANT_FOR_AUTOFILL_NO
        contentDescription = context.getString(R.string.pin_description)
        background = null
        isCursorVisible = false
        setPadding(0, 0, 0, 0)
        doAfterTextChanged { if (it?.length == LENGTH) onComplete(it.toString()) }
        setOnLongClickListener {
            PopupMenu(context, this).run {
                menu.add(R.string.paste)
                setOnMenuItemClickListener {
                    val clip = context.getSystemService(ClipboardManager::class.java).primaryClip
                    clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.let {
                        onPaste(it.toString())
                    }
                    true
                }
                show()
            }
            true
        }
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = resolveSize((WIDTH * density).toInt(), widthMeasureSpec)
        setMeasuredDimension(width, (HEIGHT * density).toInt())
    }

    override fun onDraw(canvas: Canvas) {
        val gap = GAP * density
        val middle = MIDDLE_GAP * density
        val width = (width - gap * (LENGTH - 1) - middle) / LENGTH
        val digits = text?.toString().orEmpty()
        box.color = currentTextColor
        val ink = paint
        ink.color = currentTextColor
        ink.textAlign = Paint.Align.CENTER
        ink.textSize = minOf(40 * density, width * 0.7f)
        val baseline = height / 2f - (ink.ascent() + ink.descent()) / 2
        for (index in 0 until LENGTH) {
            val left = index * (width + gap) + if (index >= LENGTH / 2) middle else 0f
            val current = isFocused && index == digits.length
            box.strokeWidth = (if (current) 4 else 2) * density
            val inset = box.strokeWidth / 2
            canvas.drawRoundRect(
                left + inset, inset, left + width - inset, height - inset,
                RADIUS * density, RADIUS * density, box,
            )
            digits.getOrNull(index)?.let {
                canvas.drawText(it.toString(), left + width / 2, baseline, ink)
            }
        }
    }

    override fun onTextChanged(text: CharSequence?, start: Int, before: Int, count: Int) {
        super.onTextChanged(text, start, before, count)
        invalidate()
    }

    private companion object {
        const val LENGTH = 6
        const val GAP = 10
        const val MIDDLE_GAP = 16
        const val WIDTH = 60 * LENGTH + GAP * (LENGTH - 1) + MIDDLE_GAP
        const val HEIGHT = 76
        const val RADIUS = 12
    }
}
