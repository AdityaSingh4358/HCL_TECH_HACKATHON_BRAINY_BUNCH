export const ticketFields = {
  title: { label: 'Title', maxLength: 200, required: true, placeholder: 'Summarize the issue in one line' },
  description: { label: 'Description', maxLength: 8000, required: true, rows: 5,
    placeholder: 'What happened and when did it start?' },
  symptoms: { label: 'Symptoms', maxLength: 4020, rows: 3, help: 'Enter each symptom on a separate line.' },
  application: { label: 'Application', maxLength: 100, placeholder: 'e.g. Employee Portal' },
  affectedService: { label: 'Affected service', maxLength: 100, placeholder: 'e.g. Single sign-on' },
  environment: { label: 'Environment', maxLength: 100, placeholder: 'e.g. Production' },
  businessImpact: { label: 'Business impact', maxLength: 2000, rows: 3,
    placeholder: 'Describe the work or users affected' },
};

export function validateTicketDraft(form) {
  const body = {};
  const errors = {};

  for (const [name, { label, maxLength, required }] of Object.entries(ticketFields)) {
    const value = String(form.get(name) ?? '').trim();
    if (!value) {
      if (required) errors[name] = `Enter a ${label.toLowerCase()}.`;
      continue;
    }
    if (name === 'symptoms') {
      const symptoms = value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
      if (symptoms.length > 20 || symptoms.some((line) => line.length > 200)) {
        errors[name] = 'Enter up to 20 symptoms with no more than 200 characters per line.';
      } else {
        body.symptoms = symptoms;
      }
    } else if (value.length > maxLength) {
      errors[name] = `${label} must be ${maxLength.toLocaleString()} characters or fewer.`;
    } else {
      body[name] = value;
    }
  }

  return { body, errors };
}
