package com.otonoj1301.ytcar.waze;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

public final class WazeBackgroundSettingsActivity extends Activity {
    private android.content.SharedPreferences prefs;
    private LinearLayout muteRow;
    private Switch autoSwitch;
    private Switch muteSwitch;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences(WazeBackgroundManager.PREFS, MODE_PRIVATE);
        buildScreen();
    }

    private void buildScreen() {
        int bg = Color.rgb(18, 18, 18);
        int fg = Color.rgb(242, 242, 242);
        int secondary = Color.rgb(175, 175, 175);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(bg);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(20), dp(14), dp(20), dp(24));
        scroll.addView(root);

        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        TextView back = text("‹", 32, fg);
        back.setGravity(Gravity.CENTER);
        header.addView(back, new LinearLayout.LayoutParams(dp(44), dp(48)));
        back.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View view) { finish(); }
        });
        TextView title = text("Nguồn cảnh báo · Waze Mod", 20, fg);
        title.setTypeface(null, Typeface.BOLD);
        header.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        root.addView(header);

        TextView intro = text(
                "Quản lý phiên Waze Mod chạy nền do YouTubeCar khởi tạo. Hệ thống cảnh báo và bong bóng Waze hiện tại vẫn hoạt động độc lập.",
                14, secondary);
        intro.setPadding(0, dp(10), 0, dp(18));
        root.addView(intro);

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(8), dp(16), dp(8));
        card.setBackgroundColor(Color.rgb(34, 34, 34));
        root.addView(card, new LinearLayout.LayoutParams(-1, -2));

        autoSwitch = new Switch(this);
        autoSwitch.setText("Tự động chạy Waze Mod ngầm");
        autoSwitch.setTextColor(fg);
        autoSwitch.setTextSize(16);
        autoSwitch.setMinHeight(dp(58));
        autoSwitch.setChecked(prefs.getBoolean(WazeBackgroundManager.KEY_AUTO_START, false));
        card.addView(autoSwitch);
        TextView autoDescription = text(
                "Tự mở Waze Mod khi vào YouTubeCar trên điện thoại hoặc Android Auto. Chỉ tự dừng phiên do YouTubeCar mở.",
                13, secondary);
        autoDescription.setPadding(0, 0, 0, dp(12));
        card.addView(autoDescription);

        muteRow = new LinearLayout(this);
        muteRow.setOrientation(LinearLayout.VERTICAL);
        muteRow.setPadding(0, dp(10), 0, dp(4));
        muteSwitch = new Switch(this);
        muteSwitch.setText("Tắt tiếng Waze Mod khi chạy ngầm");
        muteSwitch.setTextColor(fg);
        muteSwitch.setTextSize(16);
        muteSwitch.setMinHeight(dp(52));
        muteSwitch.setChecked(prefs.getBoolean(WazeBackgroundManager.KEY_MUTE, false));
        muteRow.addView(muteSwitch);
        TextView muteDescription = text(
                "Chỉ tắt tiếng phiên Waze Mod do YouTubeCar khởi tạo; không thay đổi âm thanh của phiên Waze mở thủ công.",
                13, secondary);
        muteDescription.setPadding(0, 0, 0, dp(8));
        muteRow.addView(muteDescription);
        card.addView(muteRow);
        updateMuteVisibility();

        Button access = new Button(this);
        access.setText("Cấp quyền chạy Waze Mod ngầm");
        LinearLayout.LayoutParams accessParams = new LinearLayout.LayoutParams(-1, -2);
        accessParams.topMargin = dp(18);
        root.addView(access, accessParams);
        access.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View view) {
                try {
                    WazeBackgroundManager.requestBackgroundAccess(WazeBackgroundSettingsActivity.this);
                    Toast.makeText(WazeBackgroundSettingsActivity.this,
                            "Hãy cấp quyền trong Waze Mod rồi quay lại YouTubeCar.",
                            Toast.LENGTH_LONG).show();
                } catch (RuntimeException error) {
                    Toast.makeText(WazeBackgroundSettingsActivity.this,
                            error.getMessage(), Toast.LENGTH_LONG).show();
                }
            }
        });

        autoSwitch.setOnCheckedChangeListener((button, checked) -> {
            prefs.edit().putBoolean(WazeBackgroundManager.KEY_AUTO_START, checked).apply();
            updateMuteVisibility();
            if (checked) {
                try {
                    WazeBackgroundManager.requestBackgroundAccess(this);
                } catch (RuntimeException error) {
                    Toast.makeText(this, error.getMessage(), Toast.LENGTH_LONG).show();
                }
            }
        });
        muteSwitch.setOnCheckedChangeListener((button, checked) ->
                prefs.edit().putBoolean(WazeBackgroundManager.KEY_MUTE, checked).apply());

        setContentView(scroll);
    }

    private void updateMuteVisibility() {
        if (muteRow != null) {
            muteRow.setVisibility(autoSwitch.isChecked() ? View.VISIBLE : View.GONE);
        }
    }

    private TextView text(String value, int size, int color) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        return view;
    }

    private int dp(int value) {
        return (int) (value * getResources().getDisplayMetrics().density + 0.5f);
    }
}
