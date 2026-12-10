package app.plateful;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.util.Log;

/**
 * Every 15 minutes (as often as Android allows): the server's messages while PrintWatch isn't running, e.g. for a
 * print started from another device with the app closed. Also refreshes the home screen widget (ProgressWidget).
 */
public class NoticeJob extends JobService {
    private static final int JOB = 7;

    static void schedule(Context c) {
        JobScheduler js = c.getSystemService(JobScheduler.class);
        if (js == null || js.getPendingJob(JOB) != null) return;
        js.schedule(new JobInfo.Builder(JOB, new ComponentName(c, NoticeJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(15 * 60 * 1000L)
                .build());
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        String base = Notices.base(this);
        if (base == null || PrintWatch.running) return false;
        new Thread(() -> {
            try {
                Notices.poll(this, base);
            } catch (Exception e) {
                Log.d(LocalServer.TAG, "NoticeJob: " + e);
            }
            ProgressWidget.refresh(this, base);  // home screen widget, if there is one
            jobFinished(params, false);
        }, "NoticeJob").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return false;
    }
}
