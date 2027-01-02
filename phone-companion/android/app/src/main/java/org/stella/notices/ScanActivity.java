package org.stella.notices;

import android.app.Activity;
import android.content.Intent;
import android.graphics.*;
import android.hardware.camera2.*;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.*;
import android.os.*;
import android.util.Size;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.nio.ByteBuffer;
import java.util.*;

/** Foreground scanner for one Stella code. No photo file, gallery, external intent or network. */
public final class ScanActivity extends Activity implements TextureView.SurfaceTextureListener {
    private TextureView preview;
    private TextView hint;
    private HandlerThread worker;
    private CameraDevice camera;
    private ImageReader frames;
    private Surface surface;
    private long previous;
    private int generation;
    private int attempts;
    private boolean returned;
    private final QRCodeReader reader = new QRCodeReader();

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout root = new LinearLayout(this);
        root.setGravity(Gravity.CENTER);
        root.setBackgroundColor(Color.BLACK);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(32,96,32,96);
        hint = new TextView(this);
        hint.setText("对准电脑上的「自动收件码」\n请将整个二维码放入画面");
        hint.setGravity(Gravity.CENTER);
        hint.setTextSize(19);
        hint.setTextColor(Color.WHITE);
        root.addView(hint);
        preview = new TextureView(this);
        preview.setSurfaceTextureListener(this);
        int width = getResources().getDisplayMetrics().widthPixels - 64;
        int size = Math.min(width, getResources().getDisplayMetrics().heightPixels/2);
        root.addView(preview, new LinearLayout.LayoutParams(size,size));
        Button cancel = new Button(this);
        cancel.setText("取消扫码");
        cancel.setOnClickListener(v -> finish());
        root.addView(cancel);
        setContentView(root);
    }

    @Override protected void onResume() {
        super.onResume();
        worker = new HandlerThread("StellaLocalQR");
        worker.start();
        if (preview.isAvailable()) start();
    }
    @Override protected void onPause() {
        release();
        if (worker!=null) worker.quitSafely();
        worker=null;
        super.onPause();
    }
    @Override public void onSurfaceTextureAvailable(SurfaceTexture texture,int w,int h) { if (worker!=null) start(); }
    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture texture,int w,int h) {}
    @Override public void onSurfaceTextureUpdated(SurfaceTexture texture) {}
    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture texture) { release(); return true; }
    private void release() {
        generation++;
        if (camera!=null) { camera.close(); camera=null; }
        if (frames!=null) { frames.close(); frames=null; }
        if (surface!=null) { surface.release(); surface=null; }
    }
    private void failed(int version) {
        if (version!=generation) return;
        release();
        hint.setText("无法使用相机。请检查权限或关闭其他相机应用后重试。");
    }
    private void start() {
        if (frames!=null || returned) return;
        final int version=++generation;
        CameraManager manager=getSystemService(CameraManager.class);
        try {
            String back=null;
            for (String id:manager.getCameraIdList()) {
                if (Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK).equals(
                    manager.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING))) { back=id; break; }
            }
            if (back==null) { failed(version); return; }
            CameraCharacteristics lens=manager.getCameraCharacteristics(back);
            StreamConfigurationMap map=lens.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            if (map==null) { failed(version); return; }
            List<Size> previewSizes=Arrays.asList(map.getOutputSizes(SurfaceTexture.class));
            Size size=Arrays.stream(map.getOutputSizes(ImageFormat.YUV_420_888))
                .filter(previewSizes::contains).filter(s->s.getWidth()<=1280)
                .max(Comparator.comparingInt(s->s.getWidth()*s.getHeight())).orElse(null);
            if (size==null) { failed(version); return; }
            int width=size.getWidth(), height=size.getHeight();
            SurfaceTexture texture=preview.getSurfaceTexture();
            if (texture==null) { failed(version); return; }
            texture.setDefaultBufferSize(width,height);
            surface=new Surface(texture);
            frames=ImageReader.newInstance(width,height,ImageFormat.YUV_420_888,2);
            frames.setOnImageAvailableListener(f -> scan(f,version),new Handler(worker.getLooper()));
            manager.openCamera(back,new CameraDevice.StateCallback() {
                @Override public void onOpened(CameraDevice c) {
                    if (version!=generation) { c.close(); return; }
                    camera=c;
                    try {
                        CaptureRequest.Builder capture=c.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                        capture.addTarget(surface);
                        capture.addTarget(frames.getSurface());
                        c.createCaptureSession(Arrays.asList(surface,frames.getSurface()),
                            new CameraCaptureSession.StateCallback() {
                                @Override public void onConfigured(CameraCaptureSession session) {
                                    if (version!=generation) return;
                                    try { session.setRepeatingRequest(capture.build(),null,null); }
                                    catch (CameraAccessException | IllegalStateException e) { failed(version); }
                                }
                                @Override public void onConfigureFailed(CameraCaptureSession session) { failed(version); }
                            },null);
                    } catch (CameraAccessException | IllegalArgumentException | IllegalStateException e) { failed(version); }
                }
                @Override public void onDisconnected(CameraDevice c) { c.close(); failed(version); }
                @Override public void onError(CameraDevice c,int error) { c.close(); failed(version); }
            },null);
        } catch (CameraAccessException | SecurityException | IllegalArgumentException e) { failed(version); }
    }
    private void scan(ImageReader stream,int version) {
        long now=SystemClock.elapsedRealtime();
        try (Image image=stream.acquireLatestImage()) {
            if (image==null || now-previous<160) return;
            previous=now;
            Image.Plane y=image.getPlanes()[0];
            ByteBuffer data=y.getBuffer();
            int width=image.getWidth(), height=image.getHeight();
            byte[] pixels=new byte[width*height];
            for (int row=0;row<height;row++) {
                data.position(row*y.getRowStride());
                data.get(pixels,row*width,width);
            }
            LuminanceSource source=new PlanarYUVLuminanceSource(pixels,width,height,0,0,width,height,false);
            String code=reader.decode(new BinaryBitmap(new HybridBinarizer(source))).getText();
            runOnUiThread(()->{
                if (version!=generation || returned) return;
                try { Policy.decode(code); }
                catch (IllegalArgumentException invalid) {
                    hint.setText("请在电脑「手机同步」里选择自动收件码，勿扫网页补录码。");
                    return;
                }
                returned=true;
                setResult(RESULT_OK,new Intent().putExtra("ticket",code));
                finish();
            });
        } catch (ReaderException incomplete) {
            if (++attempts==24) runOnUiThread(()->{
                if (version==generation) hint.setText("请稍微拿远一些，保持二维码四角和白边完整可见。");
            });
        } catch (IllegalStateException closed) {
            // A frame can arrive while the user is closing the scanner.
        } finally { reader.reset(); }
    }
}
